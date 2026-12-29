#-*- coding: utf-8 -*- 
########################################################################
#EM_Trainer.py
#Author: Carlos Daniel Hernández Mena
#Date: 1 November 2026
#Affiliation: ENALLT-UNAM, Mexico City.
#Usage:
#    $ python3 EM_Trainer.py --project ../Project_Files/Project.cfg
#Example:
#    $ time python3 EM_Trainer.py
#Input: WORD<TAB>PHONEME PHONEME ... (UTF-8, NFC normalization)
#Requires: Python 3 standard library only.
#Original full-EM mathematics preserved from stage 012.
#All runtime settings are read from Project.cfg and EM.cfg.
########################################################################
#IMPORTS
########################################################################
import argparse
import csv
import datetime
import hashlib
import html
import json
import logging
import math
import multiprocessing as mp
import os
import threading
import time
from concurrent.futures import ProcessPoolExecutor
from contextlib import ExitStack
import shutil
import sys
import unicodedata
from array import array
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT/'001_Corpus_Validation'))
from config_loader import (ConfigurationError, load_declarative_config,
						   project_path, read_inventory, resolve_base)

PROJECT_NAMES = {
	'PROJECT_NAME','PROJECT_LANGUAGE','PROJECT_BASE_DIR',
	'TRAINING_CORPUS_FILE','GRAPHEMES_FILE','PHONEMES_FILE',
	'CORPUS_CONFIG_FILE','EM_CONFIG_FILE','G2P_CONFIG_FILE',
	'G2P_RULES_FILE','LEXICAL_EXCEPTIONS_FILE',
	'CORPUS_RESULTS_DIR','EM_RESULTS_DIR','G2P_RESULTS_DIR',
	'LOGS_DIR','REPORTS_DIR','EMPTY_SYMBOL',
}
EM_NAMES = {
	'NUM_ITERATIONS','SMOOTHING','EXAMPLES_PER_MAPPING','SAVE_DIAGNOSTICS',
	'ALLOWED_OPERATIONS','OPERATION_FACTORS','INITIAL_OPERATION_WEIGHTS',
	'MAPPINGS_TO_MONITOR','FORBIDDEN_MAPPINGS','VALIDATION_STRENGTH',
	'VALIDATED_MAPPINGS',
}
EMPTY_SYMBOL = None
MAPPINGS_TO_MONITOR = ()

########################################################################
#FULL EM ENGINE — mathematical routines from stage 012
########################################################################
@dataclass(frozen=True)
class Ejemplo:
	palabra: str
	fonemas: tuple
	linea: int
#ENDCLASS


@dataclass
class Grafo:
	ejemplo: Ejemplo
	ancho: int
	sucesores: list  # sucesores[u] -> [(v, id_correspondencia, factor_operacion), ...]
	pares: tuple      # IDs de correspondencias presentes en las rutas completas
	inicio: int
	fin: int
#ENDCLASS


def cargar_corpus(ruta):
	ejemplos = []
	vistos = {}
	with ruta.open('r', encoding='utf-8-sig') as archivo:
		for numero, linea in enumerate(archivo, 1):
			if not linea.strip() or linea.lstrip().startswith('#'):
				continue
			#ENDIF
			columnas = linea.rstrip('\r\n').split('\t')
			if len(columnas) != 2 or not columnas[0].strip() or not columnas[1].strip():
				raise ValueError(f'Línea {numero}: formato inválido. Use PALABRA<TAB>FONEMA FONEMA ...')
			#ENDIF
			palabra = unicodedata.normalize('NFC', columnas[0].strip()).lower()
			fonemas = tuple(unicodedata.normalize('NFC', z) for z in columnas[1].split())
			if palabra in vistos:
				raise ValueError(f'Palabra repetida {palabra!r} en líneas {vistos[palabra]} y {numero}. Corrija el corpus.')
			#ENDIF
			vistos[palabra] = numero
			ejemplos.append(Ejemplo(palabra, fonemas, numero))
		#ENDFOR
	#ENDWITH
	if not ejemplos:
		raise ValueError('El corpus no contiene ejemplos válidos.')
	#ENDIF
	return ejemplos
#ENDDEF


def validar_operaciones(operaciones, factores, pesos):
	"""Comprueba que todas las operaciones configuradas son realizables."""
	if not isinstance(operaciones, (list, tuple)) or not operaciones:
		raise ValueError('OPERACIONES debe ser una lista no vacía.')
	#ENDIF
	if len(set(operaciones)) != len(operaciones):
		raise ValueError('OPERACIONES contiene tipos duplicados.')
	#ENDIF
	for tipo in operaciones:
		if (not isinstance(tipo, tuple) or len(tipo) != 2
				or not all(isinstance(v, int) and not isinstance(v, bool) for v in tipo)
				or tipo[0] < 1 or tipo[1] < 0):
			raise ValueError(f'Operación inválida: {tipo!r}. Se requiere (entrada>=1, salida>=0).')
		#ENDIF
		for nombre, mapa in [('FACTORES_OPERACION', factores), ('PESOS_INICIALES_OPERACION', pesos)]:
			if tipo not in mapa or not math.isfinite(mapa[tipo]) or mapa[tipo] <= 0.0:
				raise ValueError(f'{nombre}: falta un valor finito y positivo para {tipo}.')
			#ENDIF
		#ENDFOR
	#ENDFOR
#ENDDEF


def normalizar_decisiones(lista, nombre, operaciones, empty_symbol=None):
	"""Convierte pares ('xc','k s') en ('xc', ('k','s'))."""
	if empty_symbol is None:
		empty_symbol = EMPTY_SYMBOL
	claves = set()
	for numero, elemento in enumerate(lista, 1):
		if not isinstance(elemento, (tuple, list)) or len(elemento) != 2:
			raise ValueError(f'{nombre} {numero}: utilice ("grafemas", "fonemas").')
		#ENDIF
		entrada, salida = elemento
		if not isinstance(entrada, str) or not isinstance(salida, str):
			raise ValueError(f'{nombre} {numero}: entrada y salida deben ser cadenas.')
		#ENDIF
		entrada = unicodedata.normalize('NFC', entrada.strip()).lower()
		salida = unicodedata.normalize('NFC', salida.strip())
		if not entrada or not salida:
			raise ValueError(f'{nombre} {numero}: utilice ∅ para salida vacía.')
		#ENDIF
		if salida == empty_symbol:
			fonemas = ()
		else:
			fonemas = tuple(salida.split())
			if empty_symbol in fonemas:
				raise ValueError(f'{nombre} {numero}: ∅ debe aparecer solo.')
			#ENDIF
		#ENDIF
		tipo = (len(entrada), len(fonemas))
		if tipo not in operaciones:
			raise ValueError(f'{nombre} {numero}: {entrada!r} -> {salida!r} requiere activar la operación {tipo}.')
		#ENDIF
		clave = (entrada, fonemas)
		if clave in claves:
			raise ValueError(f'{nombre} {numero} duplicada: {entrada} -> {salida}.')
		#ENDIF
		claves.add(clave)
	#ENDFOR
	return claves
#ENDDEF


def crear_grafo_temporal(ejemplo, prohibiciones, arcos_excluidos, operaciones):
	"""Elimina prohibiciones ANTES de detectar rutas completas."""
	palabra, fonemas = ejemplo.palabra, ejemplo.fonemas
	n, m = len(palabra), len(fonemas)
	ancho = m + 1
	total = (n + 1) * ancho
	arcos = [[] for _ in range(total)]
	for i in range(n + 1):
		for j in range(m + 1):
			u = i * ancho + j
			for entrada_len, salida_len in operaciones:
				if i + entrada_len > n or j + salida_len > m:
					continue
				#ENDIF
				entrada = palabra[i:i + entrada_len]
				fonemas_salida = fonemas[j:j + salida_len]
				v = (i + entrada_len) * ancho + j + salida_len
				arcos[u].append((v, (entrada, fonemas_salida), (entrada_len, salida_len)))
			#ENDFOR
		#ENDFOR
	#ENDFOR
	# Las transiciones prohibidas desaparecen incluso antes de aplicar Forward.
	# Se cuentan los arcos estructurales excluidos (no sólo los de rutas completas).
	if prohibiciones:
		for u, salidas in enumerate(arcos):
			permitidos = []
			for v, clave, tipo in salidas:
				if clave in prohibiciones:
					arcos_excluidos[clave] += 1
				else:
					permitidos.append((v, clave, tipo))
				#ENDIF
			#ENDFOR
			arcos[u] = permitidos
		#ENDFOR
	#ENDIF
	inicio, fin = 0, total - 1
	alcanzable = [False] * total
	alcanzable[inicio] = True
	for u in range(total):
		if alcanzable[u]:
			for v, _, _ in arcos[u]:
				alcanzable[v] = True
			#ENDFOR
		#ENDIF
	#ENDFOR
	if not alcanzable[fin]:
		raise ValueError(f'No existe un alineamiento completo para {palabra!r} (línea {ejemplo.linea}) tras aplicar las prohibiciones. Revise el PANEL DE CONTROL.')
	#ENDIF
	llega_al_final = [False] * total
	llega_al_final[fin] = True
	for u in range(total - 1, -1, -1):
		if u != fin:
			llega_al_final[u] = any(llega_al_final[v] for v, _, _ in arcos[u])
		#ENDIF
	#ENDFOR
	filtrados = [[] for _ in range(total)]
	for u in range(total):
		if alcanzable[u]:
			filtrados[u] = [(v, k, tipo) for v, k, tipo in arcos[u] if llega_al_final[v]]
		#ENDIF
	#ENDFOR
	return ancho, filtrados, inicio, fin
#ENDDEF


def construir_grafos(ejemplos, factores_operacion, prohibiciones, operaciones):
	arcos_excluidos = Counter()
	temporales = [crear_grafo_temporal(e, prohibiciones, arcos_excluidos, operaciones) for e in ejemplos]
	inventario = sorted(
		{clave for _, arcos, _, _ in temporales for salidas in arcos for _, clave, _ in salidas},
		key=lambda k: (len(k[0]), k[0], len(k[1]), k[1])
	)
	ids = {clave: i for i, clave in enumerate(inventario)}
	grafos = []
	for ejemplo, (ancho, arcos, inicio, fin) in zip(ejemplos, temporales):
		sucesores = []
		presente = set()
		for salidas in arcos:
			fila = []
			for v, clave, tipo in salidas:
				idx = ids[clave]
				presente.add(idx)
				factor = factores_operacion[tipo]
				fila.append((v, idx, factor))
			#ENDFOR
			sucesores.append(fila)
		#ENDFOR
		grafos.append(Grafo(ejemplo, ancho, sucesores, tuple(sorted(presente)), inicio, fin))
	#ENDFOR
	return grafos, inventario, arcos_excluidos
#ENDDEF


def inicializar(inventario, pesos_operacion):
	"""Distribución inicial normalizada entre salidas de cada entrada."""
	por_entrada = defaultdict(list)
	for idx, (entrada, salida) in enumerate(inventario):
		por_entrada[entrada].append(idx)
	#ENDFOR
	probabilidades = [0.0] * len(inventario)
	for entrada, indices in por_entrada.items():
		grupos = defaultdict(list)
		for idx in indices:
			grupos[len(inventario[idx][1])].append(idx)
		#ENDFOR
		denominador = sum(pesos_operacion[(len(entrada), longitud)] for longitud in grupos)
		for longitud, grupo in grupos.items():
			masa = pesos_operacion[(len(entrada), longitud)] / denominador
			for idx in grupo:
				probabilidades[idx] = masa / len(grupo)
			#ENDFOR
		#ENDFOR
	#ENDFOR
	return probabilidades, por_entrada
#ENDDEF


def forward_backward(grafo, probabilidades):
	"""Alpha suma prefijos; beta suma sufijos sobre el MISMO grafo dirigido."""
	tamano = len(grafo.sucesores)
	alpha = [0.0] * tamano
	alpha[grafo.inicio] = 1.0
	for u in range(tamano):
		if alpha[u] == 0.0:
			continue
		#ENDIF
		for v, idx, factor in grafo.sucesores[u]:
			alpha[v] += alpha[u] * probabilidades[idx] * factor
		#ENDFOR
	#ENDFOR
	z = alpha[grafo.fin]
	if z <= 0.0 or not math.isfinite(z):
		raise ArithmeticError(f'Z no positivo o no finito para {grafo.ejemplo.palabra}: {z}.')
	#ENDIF
	beta = [0.0] * tamano
	beta[grafo.fin] = 1.0
	for u in range(tamano - 1, -1, -1):
		for v, idx, factor in grafo.sucesores[u]:
			beta[u] += probabilidades[idx] * factor * beta[v]
		#ENDFOR
	#ENDFOR
	if not math.isclose(beta[grafo.inicio], z, rel_tol=1e-8, abs_tol=1e-50):
		raise AssertionError(f'Alpha y beta no coinciden en {grafo.ejemplo.palabra}.')
	#ENDIF
	return alpha, beta, z
#ENDDEF


def e_step(grafos, probabilidades, n_candidatas, guardar_por_palabra=False):
	conteos = [0.0] * n_candidatas
	por_palabra = []
	suma_log_z = 0.0
	for grafo in grafos:
		alpha, beta, z = forward_backward(grafo, probabilidades)
		suma_log_z += math.log(z)
		aportes = defaultdict(float) if guardar_por_palabra else None
		for u, salidas in enumerate(grafo.sucesores):
			if alpha[u] == 0.0:
				continue
			#ENDIF
			for v, idx, factor in salidas:
				gamma = alpha[u] * probabilidades[idx] * factor * beta[v] / z
				if gamma > 0.0:
					conteos[idx] += gamma
					if guardar_por_palabra:
						aportes[idx] += gamma
					#ENDIF
				#ENDIF
			#ENDFOR
		#ENDFOR
		if guardar_por_palabra:
			por_palabra.append(aportes)
		#ENDIF
	#ENDFOR
	return conteos, suma_log_z, por_palabra
#ENDDEF


# Each process keeps a disjoint, immutable shard of graphs for the entire
# training. Only the current probability vector and the local reductions
# cross the process boundary on each iteration. No shared mutable counts.
_EM_GRAPHS = None
_EM_N_CANDIDATES = None
_EM_SHARED_P = None


def available_cpu_count():
	"""Respect process affinity and the common Linux cgroup-v2 CPU quota."""
	count = (getattr(os, 'process_cpu_count', os.cpu_count)() or 1)
	if hasattr(os, 'sched_getaffinity'):
		try:
			count = min(count, len(os.sched_getaffinity(0)))
		except OSError:
			pass
	try:
		# On Linux the process's cgroup may be below the mounted root.
		root = Path('/sys/fs/cgroup')
		for line in Path('/proc/self/cgroup').read_text().splitlines():
			if line.startswith('0::'):
				local = root / line[3:].lstrip('/')
				for folder in (local, *local.parents):
					if folder != root and root not in folder.parents:
						break
					quota_file = folder / 'cpu.max'
					if quota_file.is_file():
						quota, period = quota_file.read_text().split()
						if quota != 'max':
							count = min(count, max(1, int(quota) // int(period)))
				break
	except (OSError, ValueError, ZeroDivisionError):
		pass
	return max(1, count)


def worker_count(request, word_count):
	available = available_cpu_count()
	if request == 'auto':
		# Conservative default: avoid startup overhead on small corpora and
		# unbounded memory use on machines with many logical CPUs.
		return max(1, min(8, available, word_count // 256))
	try:
		n = int(request)
	except (ValueError, TypeError):
		raise ValueError('EM workers must be auto or a positive integer.') from None
	if n < 1:
		raise ValueError('EM workers must be auto or a positive integer.')
	return max(1, min(n, available, word_count))


def _em_worker_init(graphs, n_candidates, shared_p):
	global _EM_GRAPHS, _EM_N_CANDIDATES, _EM_SHARED_P
	_EM_GRAPHS, _EM_N_CANDIDATES, _EM_SHARED_P = graphs, n_candidates, shared_p
	# The GUI may kill the trainer on timeout. Do not leave orphan workers
	# holding its stdout pipe or consuming CPU after the trainer dies.
	parent = mp.parent_process()
	if parent is not None:
		def stop_if_parent_exits():
			parent.join()
			os._exit(1)
		threading.Thread(target=stop_if_parent_exits, daemon=True).start()


def _em_worker_step(save_words, start=None, end=None):
	# Snapshot the read-only vector; parent updates it only after all futures finish.
	values = array('d')
	values.frombytes(memoryview(_EM_SHARED_P).cast('B'))
	graphs = _EM_GRAPHS if start is None else _EM_GRAPHS[start:end]
	counts, z, words = e_step(graphs, values.tolist(), _EM_N_CANDIDATES, save_words)
	return array('d', counts), z, words


class EStepExecutor:
	"""Persistent workers; fixed shards and deterministic reduction order.

	A one-worker run uses the original e_step directly (no IPC). A separate
	one-process executor per shard makes data ownership explicit and avoids
	copying all graphs into every worker or resending them on each step.
	The standalone, single-threaded Linux CLI can alternatively inherit the
	graphs copy-on-write using a single fork pool, before any pool threads exist.
	"""
	def __init__(self, graphs, n_candidates, workers, start_method='spawn'):
		self.graphs = graphs
		self.n_candidates = n_candidates
		self.workers = workers
		self.start_method = start_method
		self.calls = 0
		self.seconds = 0.0
		self._stack = ExitStack()
		self._pools = []

	def __enter__(self):
		if self.workers > 1:
			context = mp.get_context(self.start_method)
			self._shared_p = context.RawArray('d', self.n_candidates)
			try:
				# Contiguous shards preserve corpus order for word evidence.
				self._ranges = [(len(self.graphs)*i//self.workers,
					len(self.graphs)*(i+1)//self.workers) for i in range(self.workers)]
				if self.start_method == 'fork':
					pool = ProcessPoolExecutor(max_workers=self.workers, mp_context=context,
						initializer=_em_worker_init,
						initargs=(self.graphs, self.n_candidates, self._shared_p))
					self._pools.append(self._stack.enter_context(pool))
				else:
					for start, end in self._ranges:
						pool = ProcessPoolExecutor(max_workers=1, mp_context=context,
							initializer=_em_worker_init,
							initargs=(self.graphs[start:end], self.n_candidates, self._shared_p))
						self._pools.append(self._stack.enter_context(pool))
			except BaseException:
				self._stack.close()
				raise
		return self

	def __exit__(self, *exc):
		return self._stack.__exit__(*exc)

	def step(self, probabilities, save_words=False):
		started = time.perf_counter()
		self.calls += 1
		try:
			if not self._pools:
				return e_step(self.graphs, probabilities, self.n_candidates, save_words)
			memoryview(self._shared_p).cast('B')[:] = array('d', probabilities).tobytes()
			if self.start_method == 'fork':
				futures = [self._pools[0].submit(_em_worker_step, save_words, a, b) for a,b in self._ranges]
			else:
				futures = [pool.submit(_em_worker_step, save_words) for pool in self._pools]
			counts = [0.0] * self.n_candidates
			log_z = 0.0
			contributions = []
			# Always reduce in shard order, never in completion order.
			for future in futures:
				local_counts, local_z, local_words = future.result()
				for i, value in enumerate(local_counts):
					counts[i] += value
				log_z += local_z
				contributions.extend(local_words)
			return counts, log_z, contributions
		finally:
			self.seconds += time.perf_counter() - started


def m_step(conteos, por_entrada, suavizado, bonos_validacion=None):
	nuevos = [0.0] * len(conteos)
	if bonos_validacion is None:
		bonos_validacion = [0.0] * len(conteos)
	#ENDIF
	for entrada, indices in por_entrada.items():
		denominador = sum(conteos[idx] + bonos_validacion[idx] for idx in indices) + suavizado * len(indices)
		if denominador <= 0.0:
			# Sólo posible sin smoothing y con una entrada que nunca recibió evidencia.
			for idx in indices:
				nuevos[idx] = 1.0 / len(indices)
			#ENDFOR
		else:
			for idx in indices:
				nuevos[idx] = (conteos[idx] + suavizado + bonos_validacion[idx]) / denominador
			#ENDFOR
		#ENDIF
	#ENDFOR
	return nuevos
#ENDDEF


def viterbi(grafo, probabilidades, inventario):
	"""Alineamiento MÁS probable: sólo se usa para inspección, NO para entrenar EM."""
	tamano = len(grafo.sucesores)
	dp = [-math.inf] * tamano
	back = [None] * tamano
	dp[grafo.inicio] = 0.0
	for u, salidas in enumerate(grafo.sucesores):
		if dp[u] == -math.inf:
			continue
		#ENDIF
		for v, idx, factor in salidas:
			p = probabilidades[idx] * factor
			if p <= 0.0:
				continue
			#ENDIF
			valor = dp[u] + math.log(p)
			if valor > dp[v]:
				dp[v] = valor
				back[v] = (u, idx)
			#ENDIF
		#ENDFOR
	#ENDFOR
	if back[grafo.fin] is None:
		raise ArithmeticError(f'No existe ruta Viterbi para {grafo.ejemplo.palabra}')
	#ENDIF
	recorrido = []
	cursor = grafo.fin
	while cursor != grafo.inicio:
		anterior, idx = back[cursor]
		recorrido.append(idx)
		cursor = anterior
	#ENDWHILE
	recorrido.reverse()
	return recorrido, dp[grafo.fin]
#ENDDEF


def salida_visible(fonemas):
	return ' '.join(fonemas) if fonemas else EMPTY_SYMBOL
#ENDDEF


def crear_csv(ruta, cabecera, filas):
	with ruta.open('w', encoding='utf-8-sig', newline='') as f:
		w = csv.writer(f)
		w.writerow(cabecera)
		w.writerows(filas)
	#ENDWITH
#ENDDEF


def guardar_prohibiciones(salida, prohibiciones, arcos_excluidos):
	"""Documenta qué se prohibió y cuántos arcos estructurales se eliminaron."""
	filas = []
	for entrada, fonemas in sorted(prohibiciones, key=lambda k: (len(k[0]), k[0], len(k[1]), k[1])):
		clave = (entrada, fonemas)
		n_arcos = arcos_excluidos[clave]
		estado = 'APLICADA' if n_arcos else 'SIN_COINCIDENCIAS'
		filas.append([entrada, salida_visible(fonemas), f'{len(entrada)}->{len(fonemas)}',
					  n_arcos, estado])
	#ENDFOR
	crear_csv(salida / 'prohibiciones.csv',
			 ['entrada', 'salida', 'tipo', 'arcos_estructurales_excluidos', 'estado'], filas)
#ENDDEF


def guardar_reportes(salida, grafos, inventario, por_entrada, p_inicial, p_final,
					 conteos, aportes_palabras, historial, probabilidades_por_iteracion,
					 suavizado, factores_operacion, ejemplos_por_correspondencia,
					 prohibiciones, arcos_excluidos, validadas, bonos_validacion,
					 operaciones, guardar_diagnosticos):
	salida.mkdir(parents=True, exist_ok=True)
	diagnosticos = salida / 'diagnosticos'
	if guardar_diagnosticos:
		diagnosticos.mkdir(parents=True, exist_ok=True)
	#ENDIF
	mapa_evidencias = defaultdict(list)
	for grafo, aportes in zip(grafos, aportes_palabras):
		for idx, cantidad in aportes.items():
			if cantidad >= 1e-9:
				mapa_evidencias[idx].append((grafo.ejemplo.palabra, cantidad))
			#ENDIF
		#ENDFOR
	#ENDFOR
	for indice in mapa_evidencias:
		mapa_evidencias[indice].sort(key=lambda par: (-par[1], par[0]))
	#ENDFOR

	ranking = sorted(range(len(inventario)), key=lambda i: (-conteos[i], -p_final[i], inventario[i]))
	filas_candidatas = []
	filas_especiales = []
	for idx in ranking:
		entrada, fonemas = inventario[idx]
		ejemplos = mapa_evidencias[idx]
		fila = [entrada, salida_visible(fonemas), f'{len(entrada)}->{len(fonemas)}',
				f'{p_inicial[idx]:.10f}', f'{p_final[idx]:.10f}', f'{conteos[idx]:.8f}',
				len(ejemplos), '; '.join(f'{palabra} ({aporte:.3f})' for palabra, aporte in ejemplos[:ejemplos_por_correspondencia])]
		filas_candidatas.append(fila)
		if entrada in MAPPINGS_TO_MONITOR:
			filas_especiales.append(fila)
		#ENDIF
	#ENDFOR
	encabezado_candidatas = ['entrada', 'salida', 'tipo', 'p_inicial', 'p_final', 'conteo_esperado',
							'palabras_con_aporte', 'ejemplos_y_conteos']
	#Always save the full learned model, whether diagnostics are enabled or not.
	crear_csv(salida / 'learned_mappings.csv', encabezado_candidatas, filas_candidatas)
	if guardar_diagnosticos:
		crear_csv(diagnosticos / 'candidatas.csv', encabezado_candidatas, filas_candidatas)
	#ENDIF
	if guardar_diagnosticos:
		crear_csv(diagnosticos / 'casos_especiales.csv', encabezado_candidatas, filas_especiales)
	#ENDIF
	crear_csv(salida / 'candidatas_destacadas.csv', encabezado_candidatas,
			 [fila for fila in filas_candidatas if float(fila[5]) >= 0.5 and float(fila[4]) >= 0.05])

	if guardar_diagnosticos:
		filas_evidencia = []
		for idx in ranking:
			entrada, fonemas = inventario[idx]
			for palabra, cantidad in mapa_evidencias[idx]:
				filas_evidencia.append([entrada, salida_visible(fonemas), palabra, f'{cantidad:.10f}'])
			#ENDFOR
		#ENDFOR
		if guardar_diagnosticos:
			crear_csv(diagnosticos / 'evidencias_por_palabra.csv',
				 ['entrada', 'salida', 'palabra', 'conteo_esperado_en_palabra'], filas_evidencia)
		#ENDIF

	if guardar_diagnosticos:
		filas_alineamientos = []
		for grafo in grafos:
			indices, logpeso = viterbi(grafo, p_final, inventario)
			_, _, z = forward_backward(grafo, p_final)
			alineamiento = ' | '.join(f'{inventario[idx][0]}→{salida_visible(inventario[idx][1])}' for idx in indices)
			ops = Counter(f'{len(inventario[idx][0])}->{len(inventario[idx][1])}' for idx in indices)
			filas_alineamientos.append([
				grafo.ejemplo.palabra, ' '.join(grafo.ejemplo.fonemas), alineamiento,
				f'{math.exp(logpeso - math.log(z)):.8f}', f'{logpeso:.8f}', f'{math.log(z):.8f}',
				*[ops.get(f'{a}->{b}', 0) for a, b in operaciones]
			])
		#ENDFOR
		if guardar_diagnosticos:
			crear_csv(diagnosticos / 'alineamientos.csv',
				 ['palabra', 'transcripcion', 'alineamiento_viterbi', 'posterior_ruta_viterbi',
				  'log_peso_ruta', 'log_Z', *[f'n_{a}a{b}' for a, b in operaciones]],
					 filas_alineamientos)
		#ENDIF

	if guardar_diagnosticos:
		visible = [(entrada, salida_visible(fonemas)) for entrada, fonemas in inventario]
		monitored = [idx for idx, (entrada, _) in enumerate(visible) if entrada in MAPPINGS_TO_MONITOR]
		def history_rows(indices):
			for iteration, vector in enumerate(probabilidades_por_iteracion):
				for idx in indices:
					entrada, salida_fonemas = visible[idx]
					yield [iteration, entrada, salida_fonemas, f'{vector[idx]:.10f}']
		cabecera_trayectoria = ['iteracion', 'entrada', 'salida', 'probabilidad']
		crear_csv(diagnosticos / 'historial_probabilidades.csv', cabecera_trayectoria, history_rows(range(len(inventario))))
		crear_csv(diagnosticos / 'historial_especiales.csv', cabecera_trayectoria, history_rows(monitored))
		crear_csv(diagnosticos / 'historial_iteraciones.csv',
					 ['iteracion', 'suma_log_Z', 'cambio_maximo_probabilidades'],
					 [(i, f'{logz:.10f}', f'{cambio:.10f}') for i, logz, cambio in historial])
	#ENDIF

	#Las validaciones se documentan SEPARADAS de las propuestas de EM.
	ids = {clave: idx for idx, clave in enumerate(inventario)}
	filas_validaciones = []
	for entrada, fonemas in sorted(validadas, key=lambda k: (len(k[0]), k[0], k[1])):
		idx = ids.get((entrada, fonemas))
		if idx is None:
			filas_validaciones.append([entrada, salida_visible(fonemas),
									'NO_OBSERVADA', '0', '0', '0', '0'])
		else:
			filas_validaciones.append([entrada, salida_visible(fonemas),
									'REFORZADA', f'{bonos_validacion[idx]:.6f}',
									f'{conteos[idx]:.8f}', f'{p_final[idx]:.10f}',
									str(len(mapa_evidencias[idx]))])
		#ENDIF
	#ENDFOR
	crear_csv(salida / 'correspondencias_validadas.csv',
				 ['entrada', 'salida', 'estado', 'pseudoconteos_refuerzo',
				  'conteo_esperado', 'p_final', 'palabras_con_aporte'], filas_validaciones)

	guardar_prohibiciones(salida, prohibiciones, arcos_excluidos)
	resumen = [
		'EXPERIMENTO: EM completo, descubrimiento asistido por decisiones del lingüista',
		f'Palabras únicas: {len(grafos)}',
		f'Candidatas estructurales: {len(inventario)}',
		f'Iteraciones realizadas: {len(historial)-1}',
		f'Suavizado aditivo por candidata (lambda): {suavizado}',
		f'Operaciones activas: {operaciones}',
		f'Factores por operación: {factores_operacion}',
		f'Correspondencias validadas (refuerzo suave): {len(validadas)}',
		f'Correspondencias prohibidas por el usuario: {len(prohibiciones)}',
		f'Arcos estructurales excluidos por prohibición: {sum(arcos_excluidos.values())}',
		'',
		'IMPORTANTE:',
		'- Son probabilidades P(salida | entrada), no reglas contextuales.',
		'- Las correspondencias candidatas provienen de operaciones estructurales,',
		'  no de conocimiento fonetico o del conjunto de reglas UNAM-G2P.',
		'- Los conteos esperados suman TODAS las rutas (Forward-Backward).',
		'- P(salida|entrada) alta NO demuestra que una regla contextual esté consolidada.',
		'- Los alineamientos mostrados son Viterbi SÓLO para inspección posterior.',
		'- Un posterior Viterbi bajo indica ambiguedad ENTRE LAS RUTAS MODELADAS.',
		'- No existen alineamientos correctos anotados: NO se reporta accuracy.',
		'- Las palabras repetidas se rechazan; el script no las deduplica ocultamente.',
		'- Las operaciones permitidas tienen factores configurables de complejidad.',
		'- Las validaciones sólo añaden pseudoconteos; NO obligan un alineamiento.',
		'- Suma_log_Z es un indicador del ajuste de las rutas observadas dentro',
		'  de este modelo ponderado, no una exactitud fonetica.',
		'- El smoothing grande puede ser demasiado fuerte si hay muchas candidatas.',
		'- Las prohibiciones son GLOBALES y se filtran antes de crear el inventario.',
		'- Forward, Backward, gamma, Viterbi y smoothing sólo ven arcos permitidos.',
		'- Los arcos excluidos son arcos estructurales, incluidos los no viables.',
		'- Si una prohibición elimina todas las rutas de una palabra, se detiene.',
		'',
		'Archivos principales:',
		'  resumen.txt: configuración, resultados y advertencias.',
		'  candidatas_destacadas.csv: candidatas propuestas, NO reglas aceptadas.',
		'  correspondencias_validadas.csv: decisiones positivas del lingüista.',
		'  prohibiciones.csv: decisiones negativas estrictas.',
		'  configuracion_experimento.json: parámetros de la corrida.',
		'  diagnosticos/: CSV técnicos (si GUARDAR_DIAGNOSTICOS=True).',
		'',
		'Prohibiciones definidas por el usuario:',
	]
	for entrada, fonemas in sorted(prohibiciones, key=lambda k: (len(k[0]), k[0], len(k[1]), k[1])):
		resumen.append(f'  {entrada} -> {salida_visible(fonemas)}: {arcos_excluidos[(entrada, fonemas)]} arcos eliminados')
	#ENDFOR
	resumen.extend([
		'',
		'Correspondencias validadas por el usuario:',
		*[f'  {x} -> {salida_visible(y)}' for x,y in sorted(validadas)],
		'',
		'Candidatas con mayor conteo esperado:',
	])
	for idx in ranking[:25]:
		x, y = inventario[idx]
		resumen.append(f'  {x:>3} -> {salida_visible(y):<6} conteo={conteos[idx]:8.3f}  P={p_final[idx]:.4f}')
	#ENDFOR
	(salida / 'resumen.txt').write_text('\n'.join(resumen) + '\n', encoding='utf-8')
	return ranking
#ENDDEF


########################################################################
#SAFE CONFIGURATION LOADING / INVENTORY VALIDATION
########################################################################

def positive_finite(value, name, allow_zero=False):
	if type(value) not in (int, float) or not math.isfinite(value) or (value < 0 if allow_zero else value <= 0):
		raise ConfigurationError('{} must be a finite {} number.'.format(name, 'nonnegative' if allow_zero else 'positive'))
	#ENDIF
	return float(value)
#ENDDEF


def load_settings(project_cfg):
	project_cfg = Path(project_cfg).resolve()
	project = load_declarative_config(project_cfg, PROJECT_NAMES,
		{'PROJECT_BASE_DIR','TRAINING_CORPUS_FILE','GRAPHEMES_FILE','PHONEMES_FILE',
		 'EM_CONFIG_FILE','EM_RESULTS_DIR','LOGS_DIR','REPORTS_DIR','EMPTY_SYMBOL'})
	base = resolve_base(project_cfg, project['PROJECT_BASE_DIR'])
	# Support both legacy root-Project.cfg and the portable SweetG2P project/ folder.
	if base != project_cfg.parent and not (project_cfg.parent.name == 'project' and base == project_cfg.parent.parent):
		raise ConfigurationError('Project.cfg must be at project root or within its project/ input folder: {}'.format(base))
	#ENDIF
	paths = {}
	for name, value in project.items():
		if name != 'PROJECT_BASE_DIR' and name.endswith(('_FILE','_DIR')):
			paths[name] = project_path(base, value, name)
		#ENDIF
	#ENDFOR
	phonemes = read_inventory(paths['PHONEMES_FILE'], 'Phonemes.phn')
	graphemes = read_inventory(paths['GRAPHEMES_FILE'], 'Graphemes.grp', single_character=True)
	empty = project['EMPTY_SYMBOL']
	if not isinstance(empty,str) or not empty or empty.isspace() or any(c.isspace() for c in empty):
		raise ConfigurationError('EMPTY_SYMBOL must be one nonwhitespace string.')
	#ENDIF
	if empty in phonemes:
		raise ConfigurationError('EMPTY_SYMBOL belongs in Project.cfg, not in Phonemes.phn.')
	#ENDIF
	em = load_declarative_config(paths['EM_CONFIG_FILE'], EM_NAMES, EM_NAMES)
	if type(em['NUM_ITERATIONS']) is not int or em['NUM_ITERATIONS'] < 1:
		raise ConfigurationError('NUM_ITERATIONS must be an integer >= 1.')
	#ENDIF
	if type(em['EXAMPLES_PER_MAPPING']) is not int or em['EXAMPLES_PER_MAPPING'] < 1:
		raise ConfigurationError('EXAMPLES_PER_MAPPING must be an integer >= 1.')
	#ENDIF
	if type(em['SAVE_DIAGNOSTICS']) is not bool:
		raise ConfigurationError('SAVE_DIAGNOSTICS must be True or False.')
	#ENDIF
	for name in ('SMOOTHING','VALIDATION_STRENGTH'):
		em[name] = positive_finite(em[name],name,allow_zero=True)
	#ENDFOR
	operations = em['ALLOWED_OPERATIONS']
	factors = em['OPERATION_FACTORS']
	weights = em['INITIAL_OPERATION_WEIGHTS']
	if not isinstance(operations,list) or not isinstance(factors,dict) or not isinstance(weights,dict):
		raise ConfigurationError('ALLOWED_OPERATIONS must be a list; factors and weights must be dictionaries.')
	#ENDIF
	for mapping,name in ((factors,'OPERATION_FACTORS'),(weights,'INITIAL_OPERATION_WEIGHTS')):
		for key in mapping:
			if key not in operations:
				raise ConfigurationError('{} contains an inactive operation {}.'.format(name,key))
			#ENDIF
			positive_finite(mapping[key], '{}[{}]'.format(name,key))
		#ENDFOR
	#ENDFOR
	validar_operaciones(operations, factors, weights)
	monitor=em['MAPPINGS_TO_MONITOR']
	if not isinstance(monitor,(list,tuple)) or any(not isinstance(x,str) or not x.strip() for x in monitor):
		raise ConfigurationError('MAPPINGS_TO_MONITOR must be a list of nonempty strings.')
	#ENDIF
	monitor = [unicodedata.normalize('NFC',x.strip()).lower() for x in monitor]
	if len(set(monitor)) != len(monitor):
		raise ConfigurationError('MAPPINGS_TO_MONITOR contains duplicates.')
	#ENDIF
	gset=set(graphemes)
	for x in monitor:
		if any(g not in gset for g in x):
			raise ConfigurationError('MAPPINGS_TO_MONITOR contains unknown orthographic symbol in {!r}.'.format(x))
		#ENDIF
	#ENDFOR
	for name in ('FORBIDDEN_MAPPINGS','VALIDATED_MAPPINGS'):
		if not isinstance(em[name],list):
			raise ConfigurationError('{} must be a list.'.format(name))
		#ENDIF
	#ENDFOR
	forbidden=normalizar_decisiones(em['FORBIDDEN_MAPPINGS'],'FORBIDDEN_MAPPINGS',operations,empty)
	validated=normalizar_decisiones(em['VALIDATED_MAPPINGS'],'VALIDATED_MAPPINGS',operations,empty)
	if forbidden & validated:
		raise ConfigurationError('The same mapping cannot be both forbidden and validated: {}'.format(forbidden & validated))
	#ENDIF
	for name,group in (('FORBIDDEN_MAPPINGS',forbidden),('VALIDATED_MAPPINGS',validated)):
		for input_seq,output in group:
			if any(ch not in gset for ch in input_seq):
				raise ConfigurationError('{}: unknown input character in {!r}.'.format(name,input_seq))
			#ENDIF
			if any(ph not in phonemes for ph in output):
				raise ConfigurationError('{}: unknown output phoneme in {!r}.'.format(name,output))
			#ENDIF
		#ENDFOR
	#ENDFOR
	return project_cfg,project,paths,em,graphemes,phonemes,forbidden,validated,monitor
#ENDDEF


def check_training_corpus(examples, graphemes, phonemes):
	gset=set(graphemes); pset=set(phonemes)
	for example in examples:
		unknown_g=sorted(set(example.palabra)-gset)
		unknown_p=sorted(set(example.fonemas)-pset)
		if unknown_g or unknown_p:
			raise ValueError('Corpus line {} ({!r}): unknown graphemes {}; unknown phonemes {}.'.format(
				example.linea,example.palabra,unknown_g,unknown_p))
		#ENDIF
	#ENDFOR
#ENDDEF


def write_html_report(path, output_dir, log_file, data, history, top_rows, warnings, save_diagnostics):
	path.parent.mkdir(parents=True, exist_ok=True)
	def h(x): return html.escape(str(x),quote=True)
	#ENDDEF
	def link(file,title=None):
		target=Path(file)
		relative=Path(__import__('os').path.relpath(target,path.parent)).as_posix()
		return '<a href="{}">{}</a>'.format(quote(relative,safe='/.-_'),h(title or target.name))
	#ENDDEF
	mandatory=['learned_mappings.csv','training_config.json','resumen.txt',
			   'candidatas_destacadas.csv','correspondencias_validadas.csv','prohibiciones.csv']
	optional=['diagnosticos/historial_iteraciones.csv','diagnosticos/historial_probabilidades.csv',
			  'diagnosticos/historial_especiales.csv','diagnosticos/alineamientos.csv',
			  'diagnosticos/evidencias_por_palabra.csv','diagnosticos/casos_especiales.csv',
			  'diagnosticos/candidatas.csv'] if save_diagnostics else []
	def file_items(names):
		return ''.join('<li>{}</li>'.format(link(output_dir/name,name)) for name in names if (output_dir/name).exists())
	#ENDDEF
	x_values=[r[0] for r in history]; y_values=[r[1] for r in history]
	def chart(vals, title):
		width,height=850,250
		l,r,t,b=72,24,24,50
		ymin=min(vals); ymax=max(vals)
		if ymin==ymax: ymin-=1; ymax+=1
		points=[]
		for i,y in enumerate(vals):
			xx=l + (width-l-r)*i/max(1,len(vals)-1)
			yy=height-b-(height-t-b)*(y-ymin)/(ymax-ymin)
			points.append('{:.2f},{:.2f}'.format(xx,yy))
		#ENDFOR
		ticks=''.join('<text x="{}" y="{}" font-size="12" text-anchor="end" fill="#667085">{:.4g}</text>'.format(l-10,t+(height-t-b)*j/4,ymax-(ymax-ymin)*j/4) for j in range(5))
		guides=''.join('<line x1="{}" x2="{}" y1="{}" y2="{}" stroke="#e1e6ed"/>'.format(l,width-r,t+(height-t-b)*j/4,t+(height-t-b)*j/4) for j in range(5))
		return ('<figure><figcaption>{}</figcaption><svg viewBox="0 0 {} {}" role="img" aria-label="{}" style="width:100%;height:auto;max-width:100%;">'
				'{}{}<polyline points="{}" fill="none" stroke="#2b72b9" stroke-width="2.5"/></svg></figure>').format(h(title),width,height,h(title),guides,ticks,' '.join(points))
	#ENDDEF
	history_rows=''.join('<tr><td>{}</td><td>{:.8f}</td><td>{:.8f}</td></tr>'.format(n,z,change) for n,z,change in history)
	top_html=''.join('<tr><td>{}</td><td>{}</td><td>{:.6f}</td><td>{:.5f}</td></tr>'.format(h(a),h(b),p,c) for a,b,p,c in top_rows)
	warnings_html='<ul>'+''.join('<li>{}</li>'.format(h(w)) for w in warnings)+'</ul>' if warnings else '<p>No additional warnings.</p>'
	markup="""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>EM training report</title><style>
:root{{font-family:system-ui,-apple-system,Segoe UI,sans-serif;color:#253246;background:#f6f8fb}}
body{{max-width:1450px;margin:0 auto;padding:26px 28px 70px;line-height:1.5}}
header,section{{background:#fff;border:1px solid #d9e2ec;border-radius:14px;padding:24px 28px;margin-bottom:22px}}
h1{{margin:0 0 6px}}h2{{margin:0 0 15px}}nav a{{margin-right:18px}}a{{color:#175b9a}}
.cards{{display:flex;gap:14px;flex-wrap:wrap}}.metric{{padding:13px 19px;background:#eef4fb;border-radius:10px;flex:1;min-width:150px}}
.metric strong{{font-size:1.55rem;display:block}}figure{{margin:12px 0}}figcaption{{font-weight:600;margin-bottom:12px}}
.table-wrap{{overflow-x:auto;overflow-y:visible;max-height:none}}table{{border-collapse:collapse;width:100%;min-width:650px}}
th,td{{text-align:left;padding:9px 13px;border-bottom:1px solid #e3e8ee;vertical-align:top}}th{{background:#eef3f8}}
small,.muted{{color:#657084}}code{{font-family:ui-monospace,monospace}}
</style></head><body>
<header><h1>EM Training Report</h1><p class="muted">Project: {project} — {language}</p>
<nav><a href="#overview">Overview</a><a href="#progress">Training progress</a><a href="#mappings">Learned mappings</a><a href="#files">Generated files</a><a href="#warnings">Warnings</a></nav></header>
<section id="overview"><h2>Training overview</h2><div class="cards">
<div class="metric"><strong>{words}</strong>Corpus words</div><div class="metric"><strong>{candidates}</strong>Structural mapping candidates</div>
<div class="metric"><strong>{iters}</strong>EM iterations</div><div class="metric"><strong>{lastchange:.6f}</strong>Last maximum parameter change</div></div>
<p>Corpus SHA-256: <code>{sha}</code></p>
<p class="muted">No phonetic accuracy is reported: the corpus provides word-level transcriptions, not annotated gold alignments. The summed log Z tracks model-weighted alignment scores, not transcription accuracy.</p></section>
<section id="progress"><h2>Training progress</h2>{chart}<div class="table-wrap"><table><thead><tr><th>Iteration</th><th>Sum log Z</th><th>Max. change in mapping probability</th></tr></thead><tbody>{history_rows}</tbody></table></div></section>
<section id="mappings"><h2>Mappings with highest expected counts</h2><div class="table-wrap"><table><thead><tr><th>Input</th><th>Phoneme tokens</th><th>P(output | input)</th><th>Expected count</th></tr></thead><tbody>{top_html}</tbody></table></div><p class="muted">High probability does not establish a context-sensitive rule. Consult the complete CSV for all candidates.</p></section>
<section id="files"><h2>Generated files</h2><h3>Essential results</h3><ul>{mandatory}</ul><h3>Technical diagnostics</h3>{optional}<h3>Execution log</h3><ul><li>{log_link}</li></ul></section>
<section id="warnings"><h2>Warnings</h2>{warnings}</section></body></html>""".format(
	project=h(data.get('project_name','G2P project')),language=h(data.get('project_language','unspecified')),
	words=data['words'],candidates=data['candidates'],iters=len(history)-1,lastchange=history[-1][2],sha=h(data['sha256']),
	chart=chart(y_values,'Sum log Z by iteration (not accuracy)'),history_rows=history_rows,top_html=top_html,
	mandatory=file_items(mandatory),optional='<ul>'+file_items(optional)+'</ul>' if optional else '<p>Detailed diagnostics disabled.</p>',
	log_link=link(log_file),warnings=warnings_html)
	path.write_text(markup,encoding='utf-8')
#ENDDEF


def main():
	global EMPTY_SYMBOL, MAPPINGS_TO_MONITOR
	parser=argparse.ArgumentParser(description='Full EM G2P training using external project configurations.')
	parser.add_argument('--project',type=Path,default=ROOT/'Project_Files'/'Project.cfg',help='Path to the root Project.cfg')
	parser.add_argument('--workers', default=os.environ.get('SWEETG2P_EM_WORKERS', 'auto'),
		help='EM worker processes: auto (default) or a positive integer; 1 is sequential.')
	args=parser.parse_args()
	project_cfg,project,paths,em,graphemes,phonemes,forbidden,validated,monitor=load_settings(args.project)
	EMPTY_SYMBOL=project['EMPTY_SYMBOL']; MAPPINGS_TO_MONITOR=tuple(monitor)
	corpus=paths['TRAINING_CORPUS_FILE']; output=paths['EM_RESULTS_DIR']; output.mkdir(parents=True,exist_ok=True)
	log_dir=paths['LOGS_DIR']/'em'; log_dir.mkdir(parents=True,exist_ok=True)
	report=paths['REPORTS_DIR']/'em'/'index.html'
	log_path=log_dir/('training_'+datetime.datetime.now().strftime('%Y%m%d_%H%M%S_%f')+'.log')
	logging.basicConfig(filename=log_path,level=logging.INFO,format='%(asctime)s | %(levelname)s | %(message)s',encoding='utf-8')
	logging.info('Starting EM training | project=%s',project_cfg)
	try:
		started = time.perf_counter()
		examples=cargar_corpus(corpus)
		check_training_corpus(examples,graphemes,phonemes)
		operations=em['ALLOWED_OPERATIONS']; factors=em['OPERATION_FACTORS']; weights=em['INITIAL_OPERATION_WEIGHTS']
		graph_started = time.perf_counter()
		graphs,inventory,excluded=construir_grafos(examples,factors,forbidden,operations)
		graph_seconds = time.perf_counter() - graph_started
		workers = worker_count(args.workers, len(graphs))
		if not inventory: raise ValueError('No structurally viable mappings were found.')
		#ENDIF
		p,by_input=inicializar(inventory,weights)
		initial_p=p.copy()
		ids={key:i for i,key in enumerate(inventory)}
		bonuses=[0.0]*len(inventory)
		warnings=[]
		for key in validated:
			if key in ids:
				bonuses[ids[key]]=em['VALIDATION_STRENGTH']
			else:
				warnings.append('Validated mapping {} -> {} has no structural candidate in this corpus.'.format(key[0],salida_visible(key[1])))
			#ENDIF
		#ENDFOR
		for key in sorted(forbidden):
			if excluded[key]==0:
				warnings.append('Forbidden mapping {} -> {} did not match any structural arcs.'.format(key[0],salida_visible(key[1])))
			#ENDIF
		#ENDFOR
		print('Corpus: {} words; candidate inventory: {} mappings.'.format(len(examples),len(inventory)))
		print('Enabled operations: {}'.format(operations))
		print('Forbidden mappings: {}; excluded arcs: {}.'.format(len(forbidden),sum(excluded.values())))
		for warning in warnings:
			print('WARNING:',warning)
			logging.warning(warning)
		#ENDFOR
		print(f'EM workers: {workers} ({"sequential" if workers == 1 else "parallel"}).', flush=True)
		logging.info('EM workers=%d | requested=%s | graph_seconds=%.6f', workers, args.workers, graph_seconds)
		# The E-step for the updated p also provides counts for the next
		# M-step. Keep them instead of running the same computation twice.
		# Collect per-word contributions on the last step, not a separate pass.
		# Fork only in the dedicated Linux trainer executable, never in the
		# multithreaded web server or callers importing this module.
		method = 'fork' if (__name__ == '__main__' and sys.platform.startswith('linux')
			and threading.active_count() == 1 and 'fork' in mp.get_all_start_methods()) else 'spawn'
		with EStepExecutor(graphs, len(inventory), workers, start_method=method) as executor:
			counts,z0,_=executor.step(p)
			history=[(0,z0,0.0)]
			probabilities_over_time=[p.copy()] if em['SAVE_DIAGNOSTICS'] else []
			print('Iteration  0: sum log Z = {:.6f}'.format(z0))
			logging.info('Iteration %s | sum_log_Z=%.10f',0,z0)
			for iteration in range(1,em['NUM_ITERATIONS']+1):
				new_p=m_step(counts,by_input,em['SMOOTHING'],bonuses)
				change=max(abs(a-b) for a,b in zip(p,new_p))
				p=new_p
				counts,z,contributions=executor.step(p, save_words=(iteration==em['NUM_ITERATIONS']))
				history.append((iteration,z,change))
				if em['SAVE_DIAGNOSTICS']:
					probabilities_over_time.append(p.copy())
				print('Iteration {:2d}: sum log Z = {:.6f}; max change P = {:.6f}'.format(iteration,z,change))
				logging.info('Iteration %d | sum_log_Z=%.10f | max_delta_P=%.10f',iteration,z,change)
		counts_final=counts
		logging.info('E-step calls=%d | seconds=%.6f',executor.calls,executor.seconds)
		report_started = time.perf_counter()
		# Remove known stale diagnostic files when turning the option off.
		if not em['SAVE_DIAGNOSTICS']:
			diag=output/'diagnosticos'
			for filename in ('candidatas.csv','casos_especiales.csv','evidencias_por_palabra.csv','alineamientos.csv',
				'historial_probabilidades.csv','historial_especiales.csv','historial_iteraciones.csv'):
				(diag/filename).unlink(missing_ok=True)
			#ENDFOR
		#ENDIF
		ranking=guardar_reportes(output,graphs,inventory,by_input,initial_p,p,
			counts_final,contributions,history,probabilities_over_time,
			em['SMOOTHING'],{str(k):factors[k] for k in operations},em['EXAMPLES_PER_MAPPING'],
			forbidden,excluded,validated,bonuses,operations,em['SAVE_DIAGNOSTICS'])
		sha=hashlib.sha256(corpus.read_bytes()).hexdigest()
		config_hash=hashlib.sha256(paths['EM_CONFIG_FILE'].read_bytes()).hexdigest()
		configuration={
			'empty_symbol':project['EMPTY_SYMBOL'],
			'project_name':project.get('PROJECT_NAME','G2P project'),
			'project_language':project.get('PROJECT_LANGUAGE','unspecified'),
			'corpus_file':str(corpus),'corpus_sha256':sha,'em_config_sha256':config_hash,
			'word_count':len(examples),'candidate_count':len(inventory),
			'num_iterations':em['NUM_ITERATIONS'],'smoothing':em['SMOOTHING'],
			'allowed_operations':[list(op) for op in operations],
			'operation_factors':{'{}->{}'.format(a,b):factors[(a,b)] for a,b in operations},
			'initial_operation_weights':{'{}->{}'.format(a,b):weights[(a,b)] for a,b in operations},
			'validation_strength':em['VALIDATION_STRENGTH'],
			'validated_mappings':[[x,salida_visible(y)] for x,y in sorted(validated)],
			'forbidden_mappings':[[x,salida_visible(y)] for x,y in sorted(forbidden)],
			'mappings_to_monitor':monitor,
			'save_diagnostics':em['SAVE_DIAGNOSTICS'],
			'computation': {'workers': workers, 'requested_workers': args.workers,
				'e_step_calls': executor.calls, 'e_step_seconds': executor.seconds,
				'start_method': method if workers > 1 else 'sequential',
				'graph_seconds': graph_seconds, 'report_tables_seconds': time.perf_counter() - report_started},
			'note':'Validated mappings receive pseudocounts, not mandatory contexts. Alignment factors are not normalized probabilities.',
		}
		(output/'training_config.json').write_text(json.dumps(configuration,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
		# Keep compatible provenance naming for diagnostics from earlier experiments.
		(output/'configuracion_experimento.json').write_text(json.dumps(configuration,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
		summary={'project_name':configuration['project_name'],'project_language':configuration['project_language'],
				 'words':len(examples),'candidates':len(inventory),'sha256':sha}
		top=[(inventory[idx][0],salida_visible(inventory[idx][1]),p[idx],counts_final[idx]) for idx in ranking[:30]]
		logging.info('Training finished | words=%d | mappings=%d',len(examples),len(inventory))
		write_html_report(report,output,log_path,summary,history,top,warnings,em['SAVE_DIAGNOSTICS'])
		print('\nLearned mappings: {}'.format(output/'learned_mappings.csv'))
		print('HTML report: {}'.format(report))
		print('Execution log: {}'.format(log_path))
		logging.info('Total elapsed seconds=%.6f', time.perf_counter() - started)
		print('The input corpus was not modified. No partitions were created.')
		return 0
	except Exception:
		logging.exception('EM training failed')
		print('Training failed; consult log: {}'.format(log_path),file=sys.stderr)
		raise
	#ENDTRY
#ENDDEF

if __name__=='__main__':
	try:
		sys.exit(main())
	except (ConfigurationError,ValueError,OSError,ArithmeticError) as error:
		print('ERROR:',error,file=sys.stderr)
		sys.exit(1)
	#ENDEXCEPT
#ENDIF
