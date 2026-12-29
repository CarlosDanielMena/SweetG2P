/* SweetG2P browser UI. No third-party scripts or network CDNs. */
(() => {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const escape = (v) => String(v === null || v === undefined ? '' : v).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const fmt = (x) => x === null || x === undefined ? '—' : typeof x === 'number' ? x.toLocaleString('en-US', {maximumFractionDigits:2}) : String(x);
  // A completed report retains its own measured server-side duration.
  // Never infer a duration from browser polling or from a historical report.
  function assistantDuration(seconds){
    if(typeof seconds!=='number'||!Number.isFinite(seconds)||seconds<0)return '';
    if(seconds<60)return seconds.toFixed(2)+' s';
    const whole=Math.round(seconds),hours=Math.floor(whole/3600),minutes=Math.floor(whole%3600/60),rest=whole%60;
    return (hours?hours+' h ':'')+(hours||minutes?minutes+' min ':'')+rest+' s';
  }
  function assistantTimeHTML(report){
    const time=assistantDuration(report?.elapsed_seconds);
    return time?'<p class="assistant-analysis-time">Analysis time: '+time+'</p>':'';
  }
  // Use exact counts when available, and the stored scalar for legacy views.
  function perValue(errors,tokens,legacy=null){
    if(Number.isSafeInteger(errors)&&errors>=0&&Number.isSafeInteger(tokens)&&tokens>0)return 100*errors/tokens;
    return typeof legacy==='number'&&Number.isFinite(legacy)&&legacy>=0?legacy:null;
  }
  function formatPER(errors,tokens,legacy=null){
    const value=perValue(errors,tokens,legacy);
    if(value===null)return '—';
    const measured=Number.isSafeInteger(errors)&&errors>=0&&Number.isSafeInteger(tokens)&&tokens>0;
    return value.toLocaleString('en-US',{minimumFractionDigits:measured?2:0,maximumFractionDigits:2})+'%';
  }
  // Shared report presentation for RRA, RDA and RSMA. All inputs refer to
  // saved GOLD; unknown metrics in older retained reports remain unknown.
  function assistantImpactTable(before,after,options={}){
    const {heading='Verified impact',mapsBefore=null,mapsAfter=null,
      mapsUnchanged=false,paired=null,regressions=null,primary='',simplifying=false,
      resolvedToIncorrect=0,otherIncorrectRisk=0,coverageChanged=false,lostCoverage=false}=options;
    const count=v=>Number.isSafeInteger(v)&&v>=0?v:null;
    const pct=(n,d)=>count(n)!==null&&count(d)!==null&&d>0?100*n/d:null;
    const percent=v=>v===null?'—':v.toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2})+'%';
    const difference=(a,b)=>a===null||b===null?null:b-a;
    const remaining=(n,m)=>count(n)!==null&&count(m)!==null&&n>=m?n-m:null;
    const missing=(s,k)=>count(s[k])===null;
    function normalize(s,mapCount,side){
      s=s||{};
      const incorrect=count(s.incorrect)??remaining(s.complete,s.correct);
      const uncovered=count(s.uncovered)??remaining(remaining(s.total,s.complete),s.conflicts);
      // Legacy RDA reports contain only paired PER. Use paired counts for a
      // side's global PER only if ALL its complete GOLD entries were paired.
      const wholePaired=paired&&count(paired.covered_words)!==null&&paired.covered_words===s.complete;
      const errors=count(s.phoneme_errors)??(wholePaired?count(paired[side]):null);
      const tokens=count(s.gold_phonemes)??(wholePaired?count(paired.gold_tokens):null);
      return {...s,incorrect,uncovered,phoneme_errors:errors,gold_phonemes:tokens,maps:count(s.maps)??count(mapCount)};
    }
    const a=normalize(before,mapsBefore,'errors_before'),b=normalize(after,mapsAfter,'errors_after');
    const changedPool=coverageChanged||a.complete!==b.complete||
      (paired&&count(paired.covered_words)!==null&&(paired.covered_words!==a.complete||paired.covered_words!==b.complete))||
      (a.gold_phonemes!==null&&b.gold_phonemes!==null&&a.gold_phonemes!==b.gold_phonemes);
    const lost=lostCoverage||(count(a.complete)!==null&&count(b.complete)!==null&&b.complete<a.complete)||
      (paired&&count(paired.covered_words)!==null&&paired.covered_words<a.complete);
    const incorrectDelta=difference(a.incorrect,b.incorrect);
    // Fewer incorrect words can result from loss of coverage. RSMA can
    // legitimately increase INCORRECT when a conflict becomes unambiguous.
    const incorrectNeutral=(incorrectDelta<0&&lost)||(incorrectDelta>0&&resolvedToIncorrect>=incorrectDelta&&!otherIncorrectRisk);
    const rows=[];
    function add(label,x,y,type='count',direction=0,knownChange=null){
      rows.push({label,x,y,type,direction,delta:knownChange??difference(x,y)});
    }
    add('Accuracy',pct(a.correct,a.total),pct(b.correct,b.total),'percent',1);
    add('CORRECT',count(a.correct),count(b.correct),'count',1);
    add('INCORRECT',a.incorrect,b.incorrect,'count',incorrectNeutral?0:-1);
    add('UNCOVERED',a.uncovered,b.uncovered,'count',-1);
    add('CONFLICT',count(a.conflicts),count(b.conflicts),'count',-1);
    add('PER',pct(a.phoneme_errors,a.gold_phonemes),pct(b.phoneme_errors,b.gold_phonemes),'percent',changedPool?0:-1);
    add('Phoneme errors',a.phoneme_errors,b.phoneme_errors,'count',changedPool?0:-1);
    if(paired){
      add('Paired PER',pct(paired.errors_before,paired.gold_tokens),pct(paired.errors_after,paired.gold_tokens),'percent',-1);
      if(changedPool||a.phoneme_errors===null||b.phoneme_errors===null)
        add('Paired phoneme errors',count(paired.errors_before),count(paired.errors_after),'count',-1);
    }
    add('Coverage',pct(a.complete,a.total),pct(b.complete,b.total),'percent',1);
    add('MAP rules',a.maps,b.maps,'count',simplifying?-1:0,mapsUnchanged?0:null);
    if(options.lexical)add('Lexical exceptions',count(a.exceptions),count(b.exceptions));
    add('Regressions',null,count(regressions),'count',0);
    function change(r){
      if(r.delta===null)return {text:'—',tone:'neutral'};
      const magnitude=Math.abs(r.delta);
      const formatted=r.type==='percent'?magnitude.toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2}):fmt(magnitude);
      const sign=Number(String(formatted).replace(/,/g,''))===0?0:Math.sign(r.delta);
      return {text:(sign>0?'+':sign<0?'−':'')+formatted+(r.type==='percent'?' pp':''),
        tone:sign*r.direction>0?'improved':sign*r.direction<0?'worse':'neutral'};
    }
    const format=(v,type)=>type==='percent'?percent(v):v===null?'—':fmt(v);
    let note='PER and phoneme errors measure complete GOLD pronunciations only.';
    if(changedPool)note+=' The complete GOLD reference population changed. The overall PER and phoneme-error totals may compare different words.';
    if(a.gold_phonemes===0||b.gold_phonemes===0)note+=' PER is undefined without complete GOLD reference phonemes.';
    if(paired&&count(paired.covered_words)!==null&&count(paired.gold_tokens)!==null)
      note+=' Paired PER compares the same '+fmt(paired.covered_words)+' covered GOLD words ('+fmt(paired.gold_tokens)+' reference phonemes).';
    if([a,b].some(s=>['correct','complete','conflicts','uncovered','phoneme_errors','gold_phonemes','maps'].some(k=>missing(s,k))))
      note+=' A dash indicates a metric unavailable in this report, or an undefined rate. Run a new analysis to measure missing counts.';
    return (heading?'<h3>'+escape(heading)+'</h3>':'')+
      '<div class="assistant-impact-scroll"><table class="rra-impact-table assistant-impact-table"><thead><tr><th scope="col">Metric</th><th scope="col">Current</th><th scope="col">Proposed</th><th scope="col">Change</th></tr></thead><tbody>'+
      rows.map(r=>{
        const delta=change(r),highlight=r.label===primary?' class="assistant-impact-primary"':'';
        const proposedClass=r.label==='Regressions'&&r.y>0?' class="assistant-impact-worse"':'';
        return '<tr'+highlight+'><th scope="row">'+escape(r.label)+'</th><td>'+escape(format(r.x,r.type))+'</td><td'+proposedClass+'>'+escape(format(r.y,r.type))+'</td><td class="assistant-impact-'+delta.tone+'">'+escape(delta.text)+'</td></tr>';
      }).join('')+'</tbody></table></div><p class="rra-small">'+escape(note)+'</p>';
  }
  function candidateBudget(value){return value==='all'?null:Number(value);}

  // Store complete reports in browser-local IndexedDB instead of depending
  // on the small synchronous localStorage quota. No project files are written.
  let assistantReportDB;
  function openAssistantReportDB(){
    try{if(typeof indexedDB==='undefined')return null;}catch{return null;}
    if(!assistantReportDB)assistantReportDB=new Promise(resolve=>{
      let settled=false;
      const finish=db=>{if(settled){db?.close();return;}settled=true;resolve(db);};
      try{
        const req=indexedDB.open('sweetg2p-assistant-reports',1);
        req.onupgradeneeded=()=>{if(!req.result.objectStoreNames.contains('reports'))req.result.createObjectStore('reports');};
        req.onsuccess=()=>{const db=req.result;db.onversionchange=()=>db.close();finish(db);};
        req.onerror=req.onblocked=()=>finish(null);
      }catch{finish(null);}
    });
    return assistantReportDB;
  }
  function assistantReportTransaction(db,key,rows){
    return new Promise((resolve,reject)=>{
      try{
        const writing=rows!==undefined,tx=db.transaction('reports',writing?'readwrite':'readonly');
        const store=tx.objectStore('reports');
        const req=writing?store.put(rows,key):store.get(key);
        tx.oncomplete=()=>resolve(req.result);
        tx.onerror=tx.onabort=()=>reject(tx.error||new Error('Browser report storage failed.'));
      }catch(err){reject(err);}
    });
  }
  function assistantReportStore(key,retained,valid,validEntry=entry=>valid(entry?.report),compactEntry=null){
    function accept(rows){
      if(!Array.isArray(rows))return;
      retained.clear();
      for(const row of rows.slice(-3))if(Array.isArray(row)&&typeof row[0]==='string'&&validEntry(row[1]))retained.set(row[0],row[1]);
    }
    let localRows=null;
    try{const parsed=JSON.parse(localStorage.getItem(key)||'null');if(Array.isArray(parsed)){localRows=parsed;accept(parsed);}}catch{}
    let db=null;
    const opened=openAssistantReportDB();
    const ready=opened?opened.then(async connection=>{
      db=connection;if(!db)return;
      try{
        // Fallback storage, when present, is the latest local snapshot
        // (including a clear). Migrate it before removing the old copy.
        if(localRows!==null){
          await assistantReportTransaction(db,key,[...retained]);
          try{localStorage.removeItem(key);}catch{}
        }else{
          const rows=await assistantReportTransaction(db,key);
          if(rows!==undefined)accept(rows);
        }
      }catch{db=null;}
    }):null;
    let queue=Promise.resolve();
    function fallback(rows,currentProject){
      let size=2;const kept=[];let compactedCurrent=false;
      try{
        for(let item of [...rows].reverse()){
          let n=JSON.stringify(item).length+1;
          if(size+n>1500000&&compactEntry){
            const reduced=compactEntry(item[1],entry=>size+JSON.stringify([item[0],entry]).length+1<=1500000);
            if(reduced){if(item[0]===currentProject)compactedCurrent=true;item=[item[0],reduced];n=JSON.stringify(item).length+1;}
          }
          if(size+n>1500000)continue;
          kept.unshift(item);size+=n;
        }
        localStorage.setItem(key,JSON.stringify(kept));
        return compactedCurrent?' Some reports retained in memory only (browser storage limit).':currentProject&&rows.some(([k])=>k===currentProject)&&!kept.some(([k])=>k===currentProject)?' Report retained in memory only (browser storage limit).':'';
      }catch{return ' Browser storage unavailable; report retained in memory only.';}
    }
    function save(currentProject){
      const rows=[...retained];
      if(!ready)return fallback(rows,currentProject);
      const job=queue.then(async()=>{
        await ready;
        if(db){
          try{
            await assistantReportTransaction(db,key,rows);
            try{localStorage.removeItem(key);}catch{}
            return '';
          }catch{db=null;}
        }
        return fallback(rows,currentProject);
      });
      queue=job.catch(()=>{});
      return job;
    }
    return {ready,save};
  }
  const state = {
    activeFile: null, file: null, config: null, configDraft:null, dirty:false, currentTab:'words',
    result:null, history:[], selectedWord:null, wordSearch:'', wordFilter:'all', wordSort:'status', wordVisibleLimit:650, selectedExceptionWords:new Set(),
    mappingSearch:'', mappingScope:'either', mappingOperation:'', mappingOperations:[], mappingOffset:0, mappingPageSize:50, mappings:[], mappingCount:0, selectedMappings:new Map(),
    mappingProbOperator:'gte', mappingProbThreshold:'', mappingMinExpected:'', mappingExcludeExisting:false,
    mappingSortMode:'expected', mappingDraftFilters:null,
    dialog:null, busy:false, corpusAnalysis:null, corpusValidation:null, pipelineError:null, emStale:false,
    quickCoverageDraft:{sequence:"",position:"ANYWHERE",min_words:3},quickCoveragePreview:null,quickCoverageBusy:false,quickCoverageToken:0,
    advancedCoveragePreview:null,advancedCoverageBusy:false,advancedCoverageToken:0,
    ruleEvidenceFilter:'all',ruleEvidenceSearch:'',ruleEvidencePage:1,ruleEvidenceScrollTop:0,ruleEvidenceSpelling:null,ruleEvidenceQueryToken:0,
    ruleEvidence:null,ruleEvidenceLoading:false,ruleEvidenceError:'',ruleEvidenceLoadToken:0,ruleEvidenceOutdated:false,ruleEvidenceSearchTimer:null,
    requestsSecondaryExpanded:false,
    undoStack:[],undoIndex:-1,undoInProgress:false,projectPath:null,projectEntry:null,emptySymbol:'∅',temporary:false,temporaryEdited:false,
    findQuery:'',findMatches:[],findMatchSpans:[],findPosition:-1,findReplaceOpen:false, fileTree:[], emProgress:null,
    resultOutdated:false, corpusAnalysisOutdated:false, corpusValidationOutdated:false, restoring:false, uiSavePromise:null,
    keyboardOpen:false, keyboardMode:'phonemes', keyboardInventory:null, keyboardLoading:false, keyboardRequestId:0,
    editorPositions:{}, editorZoom:100, uiPositionTimer:null, openFileBusy:false, savePromise:null, editRevision:0, emInputEdited:false,
    autoDiagnosticsSource:null, emConfigHistory:null, evaluatingRules:false, evaluationFailed:false,
    collectionBriefExists:false,collectionBriefBusy:false,
    emAssistantReport:null,emAssistantSelections:new Set(),emAssistantMode:'analyze',emAssistantBusy:false,emAssistantStatus:null,
    phonemeReplaceReport:null,phonemeReplaceBusy:false,assistantLock:null,
  };

  async function api(path, options={}) {
    const response = await fetch(path, {...options, headers: {...(options.body ? {'Content-Type':'application/json'} : {}), ...(options.headers || {})}});
    let data;
    try { data = await response.json(); } catch { data = {}; }
    if (!response.ok) {
      const detail=data.detail;
      const error=new Error(typeof detail==='string' ? detail : (detail?.message || 'Request failed ('+response.status+').'));
      error.diagnostics=Array.isArray(detail?.diagnostics)?detail.diagnostics:[];
      // Preserve HTTP status for actionable client/server-version diagnostics.
      error.status=response.status;
      throw error;
    }
    return data;
  }
  function readableError(message) {
    // Keep the full technical traceback in Diagnostics, not in the toast or headline.
    const raw=String(message||'Unknown error');
    const line=raw.split(/\r?\n/).find(part=>/\bERROR\b/i.test(part)) || raw.split(/\r?\n/)[0];
    return line.replace(/(?:\/?(?:[^\s/:]+\/)+)([^\s/:]+):(\d+):/g,'$1:$2:').trim().slice(0,220);
  }
  function toast(message, isError=false) {
    const el = $('toast'); el.textContent = message; el.className = 'toast' + (isError?' error':''); el.style.display = 'block';
    clearTimeout(toast.timeout); toast.timeout = setTimeout(() => el.style.display='none', 4500);
  }
  const analysisBlockedActions=new Set(['save','save-as','rename','rename-project','new','open','close','close-project','import','import-files','import-legacy','download','download-full','export','undo','redo']);
  const analysisBlockedIds=['saveButton','runButton','validateCorpusButton','requestButton','emButton','exportMenuButton','exportG2PButton','openRuleDiscovery','discoverRulesButton','openRuleRefinement','openMaintenance','openLexicalAssistant','openEMAssistant','emAssistantEditorShortcut','openPhonemeReplace','openSortLines','dialogAccept','projectBrowserConfirm','replaceOne','replaceAll'];
  const analysisBlockedSelector=analysisBlockedIds.map(id=>'#'+id).join(',')+', [data-rename], [data-quick-track], [data-generate-collection-brief], [data-open-advanced], [data-propose], #exceptionBatchButton, #addException, [data-cfg-action], #characterKeyboardKeys button';
  const analysisDisabled=new Map();
  function syncAnalysisLock(){
    const locked=Boolean(state.assistantLock);
    document.body.classList.toggle('assistant-analysis-locked',locked);
    $('sourceText').readOnly=locked;
    $('assistantAnalysisLock').hidden=!locked;
    $('assistantAnalysisLockText').textContent=locked?'Analysis running · Project files read-only · Notes.txt editable':'';
    $('assistantRecoveryCancel').hidden=!locked||state.assistantLock!=='reconnect';
    if(!locked){for(const [el,was] of analysisDisabled)if(el.isConnected)el.disabled=was;analysisDisabled.clear();state.lexicalRefreshControls?.();state.refinementRefreshControls?.();state.discoveryRefreshControls?.();state.maintenanceRefreshControls?.();return;}
    for(const el of document.querySelectorAll(analysisBlockedSelector+', #configFields input, #configFields select, #configFields button, [data-menu-action], #conflictCopy, #conflictAnalyze, #redundancyCopy, #redundancyAnalyze, #lexicalAnalyze, #lexicalCopy, #lexicalSelect, #lexicalDeselect, [data-lexical-word]'+(state.assistantLock==='rda'?', #refinementAnalyze, #unusedAnalyze, #unusedCopy':state.assistantLock==='rra'?', #ruleDiscoveryAnalyze, #unusedAnalyze, #unusedCopy':state.assistantLock==='ura'?', #ruleDiscoveryAnalyze, #refinementAnalyze':', #refinementAnalyze, #ruleDiscoveryAnalyze, #unusedAnalyze, #unusedCopy'))){
      if(!('disabled' in el)||el.closest('#rnRoot'))continue;
      if(el.dataset.menuAction&&!analysisBlockedActions.has(el.dataset.menuAction))continue;
      if(!analysisDisabled.has(el))analysisDisabled.set(el,el.disabled);el.disabled=true;
    }
    state.refinementRefreshControls?.();state.discoveryRefreshControls?.();state.maintenanceRefreshControls?.();
  }
  function startAnalysisLock(owner){
    if(state.assistantLock||state.busy||state.openFileBusy||state.savePromise||state.emAssistantBusy||state.phonemeReplaceBusy||state.collectionBriefBusy||semanticUpdateRunning||sortWorking||projectBrowser.loading||!$('projectBrowserOverlay').hidden||!$('dialogOverlay').classList.contains('hidden'))return false;
    state.assistantLock=owner;syncAnalysisLock();return true;
  }
  function releaseAnalysisLock(owner){
    if(state.assistantLock!==owner)return;
    state.assistantLock=null;syncAnalysisLock();rememberWorkspaceUI();
    if(pendingSemanticUpdates.requests||pendingSemanticUpdates.evaluation)scheduleSemanticUpdates();
  }
  async function reconcileAnalysisLock(owner){
    // On an interrupted poll, the server may still be running. Keep protection
    // until the server confirms that the job has actually terminated.
    if(state.assistantLock!==owner)return;
    $('assistantRecoveryCancel').hidden=false;
    try{const job=await api('/api/rules/discover/status');if(job.status!=='running'){releaseAnalysisLock(owner);return;}}catch{}
    setTimeout(()=>reconcileAnalysisLock(owner),500);
  }
  function installAnalysisLockGuards(){
    document.addEventListener('click',e=>{
      if(!state.assistantLock||e.target.closest('#rnRoot'))return;
      const control=e.target.closest(analysisBlockedSelector+', [data-menu-action], #ruleDiscoveryAnalyze, #refinementAnalyze, #unusedAnalyze, #unusedCopy, #conflictAnalyze, #conflictCopy, #redundancyAnalyze, #redundancyCopy');
      if(control&&(!control.dataset.menuAction||analysisBlockedActions.has(control.dataset.menuAction))){e.preventDefault();e.stopImmediatePropagation();}
    },true);
    document.addEventListener('keydown',e=>{
      if($('helpCenterDialog')?.open)return;
      if(!state.assistantLock||e.target.closest?.('#rnRoot'))return;
      const key=e.key.toLowerCase(),mod=e.ctrlKey||e.metaKey;
      if((mod&&['s','z','y','m','h','enter'].includes(key))||(e.target.id==='sourceText'&&key==='tab')){e.preventDefault();e.stopImmediatePropagation();}
    },true);
  }
  function setDirty(dirty) {
    const wasDirty=state.dirty;
    state.dirty = dirty;
    if(dirty && !state.restoring){state.editRevision++;state.refinementSourceChanged?.();state.discoverySourceChanged?.();state.maintenanceSourceChanged?.();state.lexicalSourceChanged?.();}
    if(dirty && state.temporary)state.temporaryEdited=true;
    // Editing is not an input change. Compare semantic content only AFTER a successful save.
    $('dirtyTag').textContent = dirty ? '● Unsaved' : 'Saved';
    $('dirtyTag').classList.toggle('unsaved',dirty);
    $('dirtyTag').classList.toggle('saved',!dirty);
    $('saveState').textContent = dirty ? '● Unsaved changes':'● All changes saved';
    $('saveState').classList.toggle('dirty',dirty);
    $('saveState').classList.toggle('saved',!dirty);
    if(wasDirty&&!dirty&&!state.restoring){state.refinementSavedInputsChanged?.();state.discoverySavedInputsChanged?.();state.maintenanceSavedInputsChanged?.();}
  }
  // Semantic icons depend on the file's configured role, never on a filename
  // extension. This also supports legacy .txt corpora and renamed .cfg files.
  const projectFileIcons = Object.freeze({
    rules: 'rulipop-file.png',
    graphemes: 'graphemes-file.svg',
    phonemes: 'phonemes-file.svg',
    exceptions: 'exceptions-file.svg',
    corpus: 'corpus-file.svg',
    project_cfg: 'project-config-file.svg',
    corpus_cfg: 'corpus-config-file.svg',
    em_cfg: 'em-config-file.svg',
    g2p_cfg: 'g2p-config-file.svg',
    notes: 'notes-file.svg',
    collection_brief: 'collection-brief-file.svg',
  });
  function fileIconHtml(key) {
    const file = projectFileIcons[key];
    return file ? `<img class="tree-icon-img" src="/static/${file}" alt="" draggable="false">` : '▤';
  }
  function showFileTree(groups) {
    state.fileTree=groups.flatMap(g=>g.files);
    state.collectionBriefExists=state.fileTree.some(f=>f.key==='collection_brief' && f.exists);
    $('fileTree').innerHTML = groups.map(g => `<div class="tree-group"><div class="tree-label">${escape(g.label)}</div>${g.files.map(f=>`<button class="tree-item" data-file="${escape(f.key)}" data-name="${escape(f.name)}" title="${escape(f.name)}"><span class="tree-icon" aria-hidden="true">${fileIconHtml(f.key)}</span><span class="tree-filename">${escape(f.name)}</span>${['notes','collection_brief'].includes(f.key)?'':`<span class="tree-rename" data-rename="${escape(f.key)}" title="Rename inline" aria-label="Rename ${escape(f.name)}">✎</span>`}</button>`).join('')}</div>`).join('');
    document.querySelectorAll('.tree-item').forEach(b=>b.addEventListener('click', e => {
      if(e.target.closest('[data-rename]')) {e.preventDefault();e.stopPropagation();renameFile(b.dataset.file);}
      else openFile(b.dataset.file);
    }));
  }
  function highlightActiveFile() {
    document.querySelectorAll('.tree-item').forEach(b=>b.classList.toggle('active', b.dataset.file===state.activeFile));
  }
  function updateEditorStatus(){
    window.SweetEditorStatus?.update($('sourceText'),$('editorCursorPosition'),$('editorSelectedLines'));
  }
  function updateLineNumbers() {
    const txt = $('sourceText').value;
    const count = txt.split('\n').length;
    $('lineNumbers').textContent = Array.from({length: count}, (_,i)=>i+1).join('\n');
    $('lineCounter').textContent = count + ' lines';
    updateEditorStatus();
  }
  const complexTypes = new Set(['string_list','operations','operation_weights','mapping_pairs','coverage_cases']);
  const positionOptions = ['ANYWHERE','INITIAL','MEDIAL','FINAL'];
  const deepCopy = (v) => JSON.parse(JSON.stringify(v));
  function cfgInput(name, index, prop, value, opts={}) {
    // Native number inputs localize their decimal separator (0.01 -> 0,01 in es-*).
    // Use an explicit ASCII-decimal text field for ALL configuration numbers.
    const numeric=!!(opts.number||opts.integer);
    const numericAttrs=numeric?` inputmode="${opts.integer?'numeric':'decimal'}" data-cfg-numeric="1" ${opts.integer?'data-cfg-integer="1" ':''}autocomplete="off" spellcheck="false"`:'';
    const shown=numeric?String(value??'').replace(/,/g,'.'):(value??'');
    return `<input class="cfg-input" type="text"${numericAttrs} data-field="${escape(name)}" data-index="${index}" data-prop="${escape(prop||'')}" value="${escape(shown)}" placeholder="${escape(opts.placeholder||'')}" aria-label="${escape(opts.label||prop||name)}">`;
  }
  function cfgSelect(name,index,prop,value) {
    return `<select class="cfg-input" data-field="${escape(name)}" data-index="${index}" data-prop="${prop}" aria-label="${prop}">${positionOptions.map(pos=>`<option value="${pos}" ${value===pos?'selected':''}>${pos}</option>`).join('')}</select>`;
  }
  function cfgRemove(name,index) {
    return `<button type="button" class="cfg-remove" data-cfg-action="remove" data-field="${escape(name)}" data-index="${index}" title="Remove entry" aria-label="Remove entry">×</button>`;
  }
  function cfgAdd(name,label='Add item') {
    return `<button type="button" class="cfg-add" data-cfg-action="add" data-field="${escape(name)}">+ ${escape(label)}</button>`;
  }
  function renderStructured(f, rows) {
    const n=f.name;
    if (f.type==='string_list') {
      return `<div class="cfg-list">${rows.map((v,i)=>`<div class="cfg-row cfg-row-list">${cfgInput(n,i,'',v,{placeholder:'Orthographic sequence'})}${cfgRemove(n,i)}</div>`).join('')}</div>${cfgAdd(n,'Add sequence')}<div class="type-tag">One orthographic sequence per field. Empty lists are allowed.</div>`;
    }
    if (f.type==='operations' && state.activeFile==='em_cfg') {
      const factors=state.configDraft.OPERATION_FACTORS||[];
      const weights=state.configDraft.INITIAL_OPERATION_WEIGHTS||[];
      // Text + inputmode avoids locale-dependent commas in type="number" controls.
      // Canonical numbers in EM.cfg and on screen always use the decimal point.
      const input=(i,field,val,label,integer=false)=>`<input class="cfg-input" type="text" inputmode="${integer?'numeric':'decimal'}" autocomplete="off" spellcheck="false" data-em-index="${i}" data-em-prop="${field}" value="${escape(val===null||val===undefined?'':String(val).replace(',', '.'))}" aria-label="${label}">`;
      return `<div class="cfg-em-guide">Drag ⠿ to reorder operations. Enter / Shift+Enter moves between cells; Ctrl+Z / Ctrl+Y undoes and redoes edits. Use a decimal point (e.g. 0.65).</div>
        <div class="cfg-em-head"><span></span><span>Graphemes</span><span>→</span><span>Phonemes</span><span>Operation factor <span class="help" title="Positive scaling factor for this operation; not a probability.">ⓘ</span></span><span>Initial EM weight <span class="help" title="Positive starting weight; updated by EM training.">ⓘ</span></span><span></span></div>
        <div class="cfg-list cfg-em-list">${rows.map((r,i)=>{
          return `<div class="cfg-em-row" data-em-row="${i}"><button type="button" class="cfg-em-grip" draggable="true" data-em-drag="${i}" aria-label="Drag operation ${i+1} to reorder; Alt+Up/Down to move" title="Drag to reorder · Alt+↑/↓">⠿</button>${input(i,'graphemes',r.graphemes,'Grapheme characters',true)}<span class="cfg-em-arrow">→</span>${input(i,'phonemes',r.phonemes,'Phoneme tokens',true)}${input(i,'factor',factors[i]?.weight??1,'Operation factor')}${input(i,'initial',weights[i]?.weight??1,'Initial EM weight')}<button type="button" class="cfg-remove" data-em-remove="${i}" aria-label="Remove operation" title="Remove this operation and its factor and weight">×</button></div>`;
        }).join('')}</div><button type="button" class="cfg-add" data-em-add="1">+ Add operation</button><div class="type-tag">0 phoneme tokens means deletion. Negative counts and duplicate operations are rejected when saving.</div>`;
    }
    if (f.type==='operations') {
      return `<div class="cfg-row-head"><span>Grapheme characters</span><span>Phoneme tokens</span><span></span></div><div class="cfg-list">${rows.map((r,i)=>`<div class="cfg-row cfg-row-operation">${cfgInput(n,i,'graphemes',r.graphemes,{integer:true,label:'Number of grapheme characters'})}${cfgInput(n,i,'phonemes',r.phonemes,{integer:true,label:'Number of phoneme tokens'})}${cfgRemove(n,i)}</div>`).join('')}</div><div class="cfg-actions">${cfgAdd(n,'Add operation')}<button type="button" class="cfg-add" data-cfg-action="sync" data-field="${escape(n)}">Synchronize factor &amp; weight rows</button></div><div class="type-tag">When adding or removing an operation, synchronize the related factor and weight tables before saving.</div>`;
    }
    if (f.type==='operation_weights') {
      return `<div class="cfg-row-head"><span>Grapheme characters</span><span>Phoneme tokens</span><span>Positive value</span><span></span></div><div class="cfg-list">${rows.map((r,i)=>`<div class="cfg-row cfg-row-weight">${cfgInput(n,i,'graphemes',r.graphemes,{integer:true})}${cfgInput(n,i,'phonemes',r.phonemes,{integer:true})}${cfgInput(n,i,'weight',r.weight,{number:true,label:'Positive factor or initial weight'})}${cfgRemove(n,i)}</div>`).join('')}</div>${cfgAdd(n,'Add factor / weight')}`;
    }
    if (f.type==='mapping_pairs') {
      return `<div class="cfg-row-head"><span>Orthographic input</span><span>Phoneme output</span><span></span></div><div class="cfg-list">${rows.map((r,i)=>`<div class="cfg-row cfg-row-pair">${cfgInput(n,i,'input',r.input,{placeholder:'e.g. xc'})}${cfgInput(n,i,'output',r.output,{placeholder:`e.g. k s or ${state.emptySymbol}`})}${cfgRemove(n,i)}</div>`).join('')}</div>${cfgAdd(n,'Add mapping pair')}<div class="type-tag">These are EM constraints, not Rulipop contextual rules.</div>`;
    }
    if (f.type==='coverage_cases') {
      return `<div class="cfg-case-list">${rows.map((c,i)=>`<details class="cfg-case" data-case="${n}:${i}" ${i===-1?'open':''}><summary><span class="cfg-case-number">${i+1}</span><span class="cfg-case-title">${escape(c.name || 'New coverage case')}</span><span class="cfg-case-collapse">Edit details</span></summary><div class="cfg-case-body"><div class="cfg-case-grid">
      <label>Case name${cfgInput(n,i,'name',c.name,{placeholder:'e.g. x_initial_sh'})}</label>
      <label>Grapheme sequence${cfgInput(n,i,'graphemes',c.graphemes,{placeholder:'e.g. x'})}</label>
      <label>Grapheme position${cfgSelect(n,i,'grapheme_position',c.grapheme_position)}</label>
      <label>Phoneme sequence${cfgInput(n,i,'phonemes',c.phonemes,{placeholder:'e.g. ʃ or *'})}</label>
      <label>Phoneme position${cfgSelect(n,i,'phoneme_position',c.phoneme_position)}</label>
      <label>Minimum words${cfgInput(n,i,'min_words',c.min_words,{integer:true})}</label></div>
      <label class="cfg-block-label">Illustrative examples <span>(one word per line; not added to the corpus)</span><textarea class="cfg-textarea" data-field="${escape(n)}" data-index="${i}" data-prop="examples" placeholder="One example per line">${escape(c.examples.join('\n'))}</textarea></label>
      <label class="cfg-block-label">Collection request <span>(for the linguist)</span><textarea class="cfg-textarea" data-field="${escape(n)}" data-index="${i}" data-prop="request" placeholder="What examples should be collected?">${escape(c.request)}</textarea></label>
      <div class="cfg-case-footer">${cfgRemove(n,i)}</div></div></details>`).join('')}</div>${cfgAdd(n,'Add coverage case')}<div class="type-tag">Positions: ANYWHERE, INITIAL, MEDIAL, FINAL. Phonemes * = no phonemic restriction.</div>`;
    }
    return '';
  }
  function renderConfigFields(data, toOpen=null) {
    const pane=$('configView'); const scroll=pane.scrollTop;
    const openRows = new Set([...pane.querySelectorAll('.cfg-case[open]')].map(el=>el.dataset.case));
    $('configFields').innerHTML = data.fields.filter(f=>!(state.activeFile==='em_cfg' && ['OPERATION_FACTORS','INITIAL_OPERATION_WEIGHTS'].includes(f.name))).map(f=>{
      const info=`<span class="help" title="${escape(f.tooltip)}" aria-label="${escape(f.tooltip)}">ⓘ</span>`;
      const corpusNames={MIN_GRAPHEME_COUNT:'Minimum words per grapheme',MIN_PHONEME_COUNT:'Minimum words per phoneme',MIN_PATTERN_COUNT:'Minimum words per tracked sequence',MAX_EXAMPLES:'Maximum examples per report item',ORTHOGRAPHIC_PATTERNS:'Spelling sequences (shared target)',TARGETED_COVERAGE_CASES:'Advanced collection goals'};
      const label=(state.activeFile==='corpus_cfg'&&corpusNames[f.name])?`${escape(corpusNames[f.name])}<span class="cfg-key">${escape(f.name)}</span>`:escape(f.name);
      const open=`<div class="cfg-field"><div class="cfg-head"><label for="cfg-${escape(f.name)}">${label}</label>${info}</div>`;
      if (!f.editable) return open+`<div class="read-only">${escape(f.value)}</div><div class="type-tag">Managed by project paths (not editable here)</div></div>`;
      const value=state.configDraft[f.name];
      if(complexTypes.has(f.type)) return open+renderStructured(f,value)+'</div>';
      if (f.type==='bool') return open + `<label><input id="cfg-${escape(f.name)}" data-cfg-simple="${escape(f.name)}" type="checkbox" ${value?'checked':''}> Enabled</label></div>`;
      // Display numerics with a literal dot regardless of Chrome's locale.
      const numeric=f.type==='number';
      const numericAttrs=numeric?` inputmode="${f.integer?'numeric':'decimal'}" autocomplete="off" spellcheck="false"`:'';
      const shown=numeric?String(value??'').replace(/,/g,'.'):(value??'');
      return open + `<input class="cfg-simple" id="cfg-${escape(f.name)}" data-cfg-simple="${escape(f.name)}" type="text"${numericAttrs} value="${escape(shown)}"><div class="type-tag">${escape(f.integer?'integer':f.type)}</div></div>`;
    }).join('');
    pane.querySelectorAll('.cfg-case').forEach(el=>{ if (openRows.has(el.dataset.case)||el.dataset.case===toOpen) el.open=true; });
    pane.scrollTop=scroll;if(state.assistantLock)syncAnalysisLock();
  }
  // 066F: one atomic snapshot contains all EM fields and all three synchronized
  // operation tables. The history belongs to the active EM.cfg form, not the
  // source-code editor; never carry undo data into another project or file.
  function emHistoryActive() { return state.activeFile==='em_cfg' && !!state.config && !!state.configDraft; }
  function resetEmHistory() {
    state.emConfigHistory=emHistoryActive()?{entries:[deepCopy(state.configDraft)],index:0}:null;
  }
  function recordEmHistory() {
    const h=state.emConfigHistory;
    if(!emHistoryActive()||!h)return;
    const snapshot=deepCopy(state.configDraft);
    if(JSON.stringify(h.entries[h.index])===JSON.stringify(snapshot))return;
    h.entries=h.entries.slice(0,h.index+1);
    h.entries.push(snapshot);
    if(h.entries.length>120)h.entries.shift();
    h.index=h.entries.length-1;
  }
  function emDraftDiffersFromSaved() {
    return state.config.fields.some(f=>f.editable && JSON.stringify(state.configDraft[f.name])!==JSON.stringify(f.value));
  }
  function emUndoRedo(step) {
    if(state.assistantLock)return;
    if(!emHistoryActive()||!state.emConfigHistory)return;
    // Include edits in the currently focused field even when it has not blurred.
    recordEmHistory();
    const h=state.emConfigHistory,next=h.index+step;
    if(next<0||next>=h.entries.length)return;
    const active=document.activeElement;
    const prop=active?.dataset?.emProp,rawIndex=active?.dataset?.emIndex;
    const activeInForm=!!active && $('configFields').contains(active);
    h.index=next;
    state.configDraft=deepCopy(h.entries[next]);
    renderConfigFields(state.config);
    setDirty(emDraftDiffersFromSaved());
    if(activeInForm&&prop!==undefined&&rawIndex!==undefined){
      const i=Math.min(Number(rawIndex),Math.max(0,state.configDraft.ALLOWED_OPERATIONS.length-1));
      const replacement=$('configFields').querySelector(`[data-em-index="${i}"][data-em-prop="${prop}"]`);
      if(replacement){replacement.focus({preventScroll:true});replacement.select();}
    }
  }
  function parseEmNumber(text) {
    const value=String(text??'').trim().replace(',', '.');
    if(!/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$/.test(value))return null;
    const n=Number(value);
    return Number.isFinite(n)?n:null;
  }
  function readCfgNumber(input, integer=false) {
    // Replacing comma is safe while typing: one character becomes one character,
    // preserving caret location. Text fields always show a decimal point.
    input.value=input.value.replace(/,/g,'.');
    const n=parseEmNumber(input.value);
    return n!==null && (!integer||Number.isInteger(n))?n:null;
  }
  let emDraggingFrom=null;
  function clearEmDragState() {
    emDraggingFrom=null;
    $('configFields').querySelectorAll('.cfg-em-dragging,.cfg-em-drop-before,.cfg-em-drop-after').forEach(el=>
      el.classList.remove('cfg-em-dragging','cfg-em-drop-before','cfg-em-drop-after'));
  }
  function moveEmOperation(from,toInsertion) {
    if(!emHistoryActive())return -1;
    const length=state.configDraft.ALLOWED_OPERATIONS.length;
    if(!Number.isInteger(from)||from<0||from>=length||!Number.isInteger(toInsertion)||toInsertion<0||toInsertion>length)return -1;
    const dest=toInsertion>from?toInsertion-1:toInsertion;
    if(dest===from)return -1;
    recordEmHistory();
    for(const name of ['ALLOWED_OPERATIONS','OPERATION_FACTORS','INITIAL_OPERATION_WEIGHTS']){
      const array=state.configDraft[name];
      array.splice(dest,0,array.splice(from,1)[0]);
    }
    recordEmHistory();setDirty(true);renderConfigFields(state.config);
    return dest;
  }
  function emCellKeydown(e) {
    if(!emHistoryActive())return;
    const handle=e.target.closest('[data-em-drag]');
    if(handle&&e.altKey&&(e.key==='ArrowUp'||e.key==='ArrowDown')){
      e.preventDefault();
      const i=Number(handle.dataset.emDrag);
      const next=moveEmOperation(i,e.key==='ArrowUp'?i-1:i+2);
      if(next>=0)$('configFields').querySelector(`[data-em-drag="${next}"]`)?.focus({preventScroll:true});
      return;
    }
    const current=e.target.closest('[data-em-index]');
    if(!current||e.key!=='Enter'||e.altKey||e.ctrlKey||e.metaKey)return;
    e.preventDefault();
    const inputs=[...$('configFields').querySelectorAll('.cfg-em-row [data-em-index]')];
    const i=inputs.indexOf(current),target=inputs[i+(e.shiftKey?-1:1)];
    if(target){target.focus({preventScroll:true});target.select();}
    else if(!e.shiftKey)$('configFields').querySelector('[data-em-add]')?.focus({preventScroll:true});
  }
  function emDragStart(e) {
    if(!emHistoryActive())return;
    const grip=e.target.closest('[data-em-drag]');
    if(!grip)return;
    emDraggingFrom=Number(grip.dataset.emDrag);
    e.dataTransfer?.setData('text/plain',String(emDraggingFrom));
    if(e.dataTransfer)e.dataTransfer.effectAllowed='move';
    grip.closest('.cfg-em-row')?.classList.add('cfg-em-dragging');
  }
  function emDragOver(e) {
    if(emDraggingFrom===null||!emHistoryActive())return;
    const row=e.target.closest('.cfg-em-row');
    if(!row)return;
    e.preventDefault();
    if(e.dataTransfer)e.dataTransfer.dropEffect='move';
    $('configFields').querySelectorAll('.cfg-em-drop-before,.cfg-em-drop-after').forEach(el=>el.classList.remove('cfg-em-drop-before','cfg-em-drop-after'));
    const after=e.clientY>row.getBoundingClientRect().top+row.getBoundingClientRect().height/2;
    row.classList.add(after?'cfg-em-drop-after':'cfg-em-drop-before');
  }
  function emDrop(e) {
    if(emDraggingFrom===null||!emHistoryActive())return;
    const row=e.target.closest('.cfg-em-row');
    if(!row){clearEmDragState();return;}
    e.preventDefault();
    const after=e.clientY>row.getBoundingClientRect().top+row.getBoundingClientRect().height/2;
    const from=emDraggingFrom,to=Number(row.dataset.emRow)+(after?1:0);
    clearEmDragState();
    moveEmOperation(from,to);
  }

  function updateConfigValue(e) {
    const t=e.target;
    if(t.dataset.emIndex!==undefined) {
      const index=Number(t.dataset.emIndex), prop=t.dataset.emProp;
      t.value=t.value.replace(/,/g,'.');
      const value=parseEmNumber(t.value);
      // Accept pasted comma-based input and show a decimal point immediately.
      if(e.type==='change' && value!==null)t.value=String(value);
      const operation=state.configDraft.ALLOWED_OPERATIONS[index];
      if(!operation)return;
      if(prop==='graphemes'||prop==='phonemes')operation[prop]=value;
      else if(prop==='factor'||prop==='initial') {
        const key=prop==='factor'?'OPERATION_FACTORS':'INITIAL_OPERATION_WEIGHTS';
        state.configDraft[key][index].weight=value;
      }
      // Preserve row identity and its paired values even while numbers are edited.
      for(const key of ['OPERATION_FACTORS','INITIAL_OPERATION_WEIGHTS']) {
        const row=state.configDraft[key][index];
        if(row){row.graphemes=operation.graphemes;row.phonemes=operation.phonemes;}
      }
      setDirty(true);return;
    }
    const name=t.dataset.cfgSimple;
    if(name){
      const f=state.config.fields.find(x=>x.name===name);
      state.configDraft[name] = f.type==='bool'? t.checked : f.type==='number'? readCfgNumber(t,!!f.integer) : t.value;
      setDirty(true); return;
    }
    const field=t.dataset.field;
    if(!field || t.dataset.index===undefined) return;
    const i=Number(t.dataset.index), prop=t.dataset.prop;
    const v=t.tagName==='TEXTAREA'&&prop==='examples' ? t.value.split(/\r?\n/).map(x=>x.trim()).filter(Boolean) :
      (t.dataset.cfgNumeric==='1' ? readCfgNumber(t,t.dataset.cfgInteger==='1') : t.value);
    if(prop) state.configDraft[field][i][prop]=v;
    else state.configDraft[field][i]=v;
    setDirty(true);
  }
  function updateConfigCollection(event) {
    const rem=event.target.closest('[data-em-remove]');
    const add=event.target.closest('[data-em-add]');
    if((rem||add) && state.activeFile==='em_cfg') {
      recordEmHistory();
      if(rem) {
        const i=Number(rem.dataset.emRemove);
        for(const key of ['ALLOWED_OPERATIONS','OPERATION_FACTORS','INITIAL_OPERATION_WEIGHTS'])state.configDraft[key].splice(i,1);
      } else {
        state.configDraft.ALLOWED_OPERATIONS.push({graphemes:null,phonemes:null});
        for(const key of ['OPERATION_FACTORS','INITIAL_OPERATION_WEIGHTS'])state.configDraft[key].push({graphemes:null,phonemes:null,weight:1});
      }
      recordEmHistory();setDirty(true);renderConfigFields(state.config);return;
    }
    const b=event.target.closest('[data-cfg-action]'); if(!b) return;
    const name=b.dataset.field, action=b.dataset.cfgAction, i=Number(b.dataset.index);
    const field=state.config.fields.find(f=>f.name===name);
    if (!field || !field.editable) return;
    const arr=state.configDraft[name];
    if(action==='sync'){
      const ops=state.configDraft.ALLOWED_OPERATIONS;
      if(ops.some(o=>!Number.isInteger(o.graphemes)||o.graphemes<1||!Number.isInteger(o.phonemes)||o.phonemes<0)){
        toast('Complete the grapheme and phoneme counts before synchronizing.',true);return;
      }
      if(new Set(ops.map(o=>`${o.graphemes}:${o.phonemes}`)).size!==ops.length){
        toast('Operations must be unique before synchronizing.',true);return;
      }
      for(const key of ['OPERATION_FACTORS','INITIAL_OPERATION_WEIGHTS']){
        const saved=new Map(state.configDraft[key].map(x=>[`${x.graphemes}:${x.phonemes}`,x.weight]));
        state.configDraft[key]=ops.map(o=>({...o,weight:saved.get(`${o.graphemes}:${o.phonemes}`)??1}));
      }
      setDirty(true); renderConfigFields(state.config); toast('Factor and weight rows synchronized (new values default to 1).');return;
    }
    if(action==='remove') arr.splice(i,1);
    else if(action==='add') {
      const empty = {
        string_list:'', operations:{graphemes:null,phonemes:null},
        operation_weights:{graphemes:null,phonemes:null,weight:1},
        mapping_pairs:{input:'',output:''},
        coverage_cases:{name:'',graphemes:'',grapheme_position:'ANYWHERE',phonemes:'*',phoneme_position:'ANYWHERE',min_words:1,examples:[],request:''},
      }[field.type];
      arr.push(deepCopy(empty));
    }
    setDirty(true);
    renderConfigFields(state.config,action==='add'&&field.type==='coverage_cases'?`${name}:${arr.length-1}`:null);
  }
  function setupConfigEvents() {
    const pane=$('configFields');
    pane.addEventListener('input',updateConfigValue);
    pane.addEventListener('change',e=>{updateConfigValue(e);if(emHistoryActive())recordEmHistory();});
    pane.addEventListener('click',updateConfigCollection);
    pane.addEventListener('keydown',emCellKeydown);
    pane.addEventListener('dragstart',emDragStart);
    pane.addEventListener('dragover',emDragOver);
    pane.addEventListener('drop',emDrop);
    pane.addEventListener('dragend',clearEmDragState);
  }
  // Zoom is a presentation preference, independent of the file bytes or undo stack.
  // Text and line numbers always share the same font-size/line-height.
  const EDITOR_ZOOM_MIN=80, EDITOR_ZOOM_MAX=200, EDITOR_ZOOM_STEP=10;
  function setEditorZoom(requested,{persist=true}={}) {
    const parsed=Number(requested);
    const normalized=Number.isFinite(parsed)
      ? Math.max(EDITOR_ZOOM_MIN,Math.min(EDITOR_ZOOM_MAX,Math.round(parsed/EDITOR_ZOOM_STEP)*EDITOR_ZOOM_STEP))
      : 100;
    const source=$('sourceText');
    const oldStyle=getComputedStyle(source);
    const oldLineHeight=parseFloat(oldStyle.lineHeight)||20.574;
    const oldScrollTop=source.scrollTop, oldScrollLeft=source.scrollLeft;
    const previous=state.editorZoom;
    state.editorZoom=normalized;
    $('editorView').style.setProperty('--source-zoom-font-size',(12.7*normalized/100)+'px');
    $('editorZoomReset').textContent=normalized+'%';
    $('editorZoomOut').disabled=normalized<=EDITOR_ZOOM_MIN;
    $('editorZoomIn').disabled=normalized>=EDITOR_ZOOM_MAX;
    if(previous!==normalized && !$('editorView').hidden){
      const nextLineHeight=parseFloat(getComputedStyle(source).lineHeight)||oldLineHeight;
      source.scrollTop=Math.max(0,Math.round(oldScrollTop*nextLineHeight/oldLineHeight));
      source.scrollLeft=Math.max(0,Math.round(oldScrollLeft*normalized/Math.max(previous,1)));
      $('lineNumbers').scrollTop=source.scrollTop;
      renderFindHighlights();
    }
    if(persist && previous!==normalized)rememberWorkspaceUI();
  }
  // Preview 0.2.41: a local, inventory-driven character keyboard.
  // Never mutate text until a symbol is deliberately pressed by the user.
  function keyboardSymbols(mode) {
    const inventory=state.keyboardInventory;
    if(!inventory)return [];
    const base=Array.isArray(inventory[mode])?inventory[mode].slice():[];
    if(mode==='phonemes') {
      const empty=String(state.emptySymbol||'').trim();
      if(empty)return [empty,...base.filter(symbol=>symbol!==empty)];
    }
    return base;
  }
  function renderCharacterKeyboard() {
    const panel=$('characterKeyboard');
    panel.hidden=!!state.config || !state.activeFile;
    $('characterKeyboardBody').hidden=!state.keyboardOpen;
    $('characterKeyboardToggle').setAttribute('aria-expanded',String(state.keyboardOpen));
    $('characterKeyboardChevron').textContent=state.keyboardOpen?'▾':'▴';
    $('characterKeyboardToggle').title=state.keyboardOpen?'Hide user character keyboard':'Show user phoneme and grapheme keyboard';
    for(const [key,mode] of [['keyboardPhonemes','phonemes'],['keyboardGraphemes','graphemes']]){
      const selected=state.keyboardMode===mode;
      $(key).classList.toggle('active',selected);
      $(key).setAttribute('aria-pressed',String(selected));
    }
    const status=$('characterKeyboardStatus'),container=$('characterKeyboardKeys');
    container.replaceChildren();
    if(!state.keyboardOpen)return;
    if(state.keyboardLoading){status.textContent='Loading project inventory…';return;}
    const inventory=state.keyboardInventory;
    if(!inventory){status.textContent='Open the keyboard to load project symbols.';return;}
    const symbols=keyboardSymbols(state.keyboardMode);
    status.textContent=inventory[state.keyboardMode+'_error'] ||
      (symbols.length+' symbol'+(symbols.length===1?'':'s')+' from '+
        (state.keyboardMode==='phonemes'?'Phonemes.phn · EMPTY_SYMBOL first':'Graphemes.grp'));
    if(!symbols.length)return;
    const fragment=document.createDocumentFragment();
    for(const symbol of symbols){
      const button=document.createElement('button');
      button.type='button';button.className='character-keyboard-key';
      button.textContent=symbol;button.dataset.symbol=symbol;
      button.title='Insert '+symbol+' at the editor cursor';
      button.setAttribute('aria-label','Insert symbol '+symbol);
      fragment.appendChild(button);
    }
    container.appendChild(fragment);
  }
  async function loadCharacterKeyboard() {
    const ticket=++state.keyboardRequestId;
    const project=state.projectPath;
    state.keyboardLoading=true;
    renderCharacterKeyboard();
    try{
      const data=await api('/api/editor/keyboard');
      if(ticket!==state.keyboardRequestId || project!==state.projectPath)return;
      state.keyboardInventory=data;
    }catch(error){
      if(ticket!==state.keyboardRequestId || project!==state.projectPath)return;
      state.keyboardInventory={phonemes:[],graphemes:[],
        phonemes_error:'Cannot load keyboard: '+readableError(error.message),
        graphemes_error:'Cannot load keyboard: '+readableError(error.message)};
    }finally{
      if(ticket===state.keyboardRequestId && project===state.projectPath){
        state.keyboardLoading=false;renderCharacterKeyboard();
      }
    }
  }
  function insertKeyboardSymbol(symbol) {
    if(state.assistantLock)return;
    if(!state.activeFile || state.config || $('editorView').hidden || typeof symbol!=='string')return;
    const allowed=keyboardSymbols(state.keyboardMode);
    if(!Array.isArray(allowed) || !allowed.includes(symbol))return;
    const editor=$('sourceText');
    const start=editor.selectionStart,end=editor.selectionEnd;
    const top=editor.scrollTop,left=editor.scrollLeft;
    // setRangeText handles selections and Unicode; our existing input handler
    // records this edit in SweetG2P's own Ctrl+Z / Ctrl+Y history.
    editor.setRangeText(symbol,start,end,'end');
    editor.dispatchEvent(new Event('input',{bubbles:true}));
    editor.focus({preventScroll:true});
    editor.scrollTop=top;editor.scrollLeft=left;
    $('lineNumbers').scrollTop=editor.scrollTop;
    captureEditorPosition();scheduleWorkspaceUI();
  }
  function setupCharacterKeyboard() {
    $('characterKeyboardToggle').addEventListener('click',async()=>{
      state.keyboardOpen=!state.keyboardOpen;
      renderCharacterKeyboard();
      if(state.keyboardOpen)await loadCharacterKeyboard();
    });
    for(const [id,mode] of [['keyboardPhonemes','phonemes'],['keyboardGraphemes','graphemes']]){
      $(id).addEventListener('click',()=>{state.keyboardMode=mode;renderCharacterKeyboard();});
    }
    $('characterKeyboardKeys').addEventListener('click',event=>{
      const key=event.target.closest('.character-keyboard-key');
      if(key)insertKeyboardSymbol(key.dataset.symbol);
    });
  }
  // Cursor and scroll are per project AND per source file, not global editor state.
  function captureEditorPosition(){
    if(!state.activeFile || state.config || state.restoring)return;
    const el=$('sourceText');
    state.editorPositions[state.activeFile]={
      start:el.selectionStart,end:el.selectionEnd,
      top:Math.max(0,Math.round(el.scrollTop)),left:Math.max(0,Math.round(el.scrollLeft))
    };
  }
  function restoreEditorPosition(key){
    const el=$('sourceText'),saved=state.editorPositions[key];
    if(!saved){el.setSelectionRange(0,0);el.scrollTop=0;el.scrollLeft=0;}
    else {
      const length=el.value.length;
      const start=Math.max(0,Math.min(length,saved.start||0));
      const end=Math.max(start,Math.min(length,saved.end||start));
      el.setSelectionRange(start,end);
      el.scrollTop=Math.max(0,saved.top||0);
      el.scrollLeft=Math.max(0,saved.left||0);
    }
    $('lineNumbers').scrollTop=el.scrollTop;
    updateEditorStatus();
  }
  function rememberWorkspaceUI(){
    // Serialize requests so old selections cannot overwrite a newer selection.
    if(state.restoring || !state.activeFile || !state.projectPath)return;
    if(state.assistantLock){captureEditorPosition();return;}
    captureEditorPosition();
    const payload={project:state.projectPath,tab:state.currentTab,file:state.activeFile,
      editor_positions:deepCopy(state.editorPositions),editor_zoom:state.editorZoom};
    state.uiSavePromise=(state.uiSavePromise||Promise.resolve()).catch(()=>{}).then(()=>
      api('/api/workspace/ui',{method:'POST',body:JSON.stringify(payload)})
    ).catch(err=>console.warn('Workspace view was not saved:',err.message));
  }
  function scheduleWorkspaceUI(){
    if(state.restoring || state.config || !state.activeFile)return;
    captureEditorPosition();
    clearTimeout(state.uiPositionTimer);
    state.uiPositionTimer=setTimeout(()=>{state.uiPositionTimer=null;rememberWorkspaceUI();},750);
  }
  async function flushWorkspaceUI(){
    clearTimeout(state.uiPositionTimer);state.uiPositionTimer=null;
    rememberWorkspaceUI();
    if(state.uiSavePromise)await state.uiSavePromise;
  }
  function markTabUpdated(tab) {
    const node=document.querySelector(`.tab[data-tab="${tab}"]`);
    if(node && state.currentTab!==tab){node.classList.add('updated');node.title='New results available';}
  }
  // 066BB: only a SAVED, linguistically meaningful change can invalidate a view.
  // A pending update is not itself a reason to display an attention dot.
  let semanticUpdateTimer=null,semanticUpdateRunning=false;
  const pendingSemanticUpdates={requests:false,evaluation:false};
  let semanticGeneration=0;
  function scheduleSemanticUpdates(){
    clearTimeout(semanticUpdateTimer);
    semanticUpdateTimer=setTimeout(runSemanticUpdates,700);
  }
  async function runSemanticUpdates(){
    semanticUpdateTimer=null;
    if(semanticUpdateRunning)return;
    if(state.busy||state.assistantLock||state.savePromise||state.dirty){scheduleSemanticUpdates();return;}
    if(!pendingSemanticUpdates.requests && !pendingSemanticUpdates.evaluation)return;
    const project=state.projectPath,generation=semanticGeneration;
    semanticUpdateRunning=true;
    try{
      if(pendingSemanticUpdates.requests){
        pendingSemanticUpdates.requests=false;
        try{
          const report=await api('/api/corpus/analyze',{method:'POST'});
          if(project!==state.projectPath)return;
          if(generation!==semanticGeneration){pendingSemanticUpdates.requests=true;return;}
          state.corpusAnalysis=report;state.corpusAnalysisOutdated=false;
          // Rule evidence belongs exclusively to Rule Evaluation.
          markTabUpdated('requests');
          if(state.currentTab==='requests')refreshActiveTabInPlace();
          // The GOLD search is live; repeat it only if a query is active.
          if(state.quickCoverageDraft.sequence.trim())scheduleQuickCoverageSearch();
          if(state.advancedCoveragePreview)await refreshAdvancedCoverageAfterAnalysis();
        }catch(err){console.warn('Automatic collection refresh failed:',err.message);}
      }
      if(pendingSemanticUpdates.evaluation){
        pendingSemanticUpdates.evaluation=false;
        // Never silently evaluate a changed rule set or lexical exception list.
        if(state.result && state.resultOutdated){
          try{
            const r=await api('/api/run',{method:'POST'});
            if(project!==state.projectPath)return;
            if(generation!==semanticGeneration){pendingSemanticUpdates.evaluation=true;return;}
            applyResult(r);
            // Rule evidence refreshes independently when the evaluation tab is visible.
          }catch(err){console.warn('Automatic GOLD reevaluation failed:',err.message);}
        }
      }
    }finally{
      semanticUpdateRunning=false;
      if(project===state.projectPath && (pendingSemanticUpdates.requests||pendingSemanticUpdates.evaluation))scheduleSemanticUpdates();
    }
  }
  function markSnapshotOutdated(key) {
    state.refinementSourceChanged?.();state.discoverySourceChanged?.();state.maintenanceSourceChanged?.();state.lexicalSourceChanged?.();
    ++semanticGeneration;
    if(['rules','exceptions'].includes(key))pendingSemanticUpdates.evaluation=false;
    const autoEvaluate=key==='corpus' && !!state.result && !state.resultOutdated;
    if(['rules','corpus','graphemes','phonemes','exceptions','project_cfg','g2p_cfg'].includes(key)){
      if(state.result)state.resultOutdated=true;
      invalidateRuleEvidence();
    }
    if(['corpus','graphemes','phonemes','corpus_cfg'].includes(key)){
      if(state.corpusAnalysis){
        state.corpusAnalysisOutdated=true;
        pendingSemanticUpdates.requests=true;
      }
    }
    if(['corpus','graphemes','phonemes','corpus_cfg'].includes(key) && state.corpusValidation){
      state.corpusValidationOutdated=true;
    }
    if(autoEvaluate)pendingSemanticUpdates.evaluation=true;
    if(['corpus','phonemes','graphemes','corpus_cfg','em_cfg','project_cfg'].includes(key)){
      state.emInputEdited=true;updateEMRetrainHint();
    }
    // Rulipop annotations on EM cards are lightweight; never mark EM as stale.
    if(['rules','exceptions'].includes(key) && state.currentTab==='mappings')loadMappings();
    if(pendingSemanticUpdates.requests||pendingSemanticUpdates.evaluation)scheduleSemanticUpdates();
    updateStats();refreshActiveTabInPlace();
  }
  function updateEMRetrainHint() {
    const hint=$('emRetrainHint');
    if(!hint)return;
    const stale=state.emStale||state.emInputEdited;
    hint.hidden=!stale;
    hint.textContent=state.emStale
      ? 'Existing EM mappings are outdated. The last trained mappings remain available for reference; probabilities and counts reflect the earlier corpus/settings. Retraining is optional.'
      : 'Corpus or EM settings changed. Retraining is optional if you want updated mappings.';
  }
  function restoredPayload(saved,kind) {return saved?.views?.[kind]?.payload||null;}
  async function restoreProject(data) {
    closeDiagnostics();
    const restored=data.restored||{}, views=restored.views||{};
    state.result=restoredPayload(restored,'evaluation')||data.result||null;
    state.corpusAnalysis=restoredPayload(restored,'requests');
    invalidateRuleEvidence();state.ruleEvidence=null;state.ruleEvidenceLoading=false;state.ruleEvidenceError='';state.ruleEvidenceOutdated=false;
    state.corpusValidation=restoredPayload(restored,'validation');
    state.resultOutdated=!!views.evaluation?.outdated;
    state.corpusAnalysisOutdated=!!views.requests?.outdated;
    state.corpusValidationOutdated=!!views.validation?.outdated;
    state.history=data.history||state.result?.history||[];
    state.evaluatingRules=false;state.evaluationFailed=false;
    state.emInputEdited=false;
    pendingSemanticUpdates.requests=false;pendingSemanticUpdates.evaluation=false;++semanticGeneration;
    clearTimeout(semanticUpdateTimer);semanticUpdateTimer=null;
    state.discoveryProjectChanged?.((state.assistantProjectKey||state.projectPath));
    const emDialog=$('emAssistantDialog');if(emDialog?.open)emDialog.close();
    state.emAssistantReport=null;state.emAssistantStatus=null;state.emAssistantSelections.clear();
    ++emAssistantStatusToken;
    state.currentTab=({diagnostics:'words',progress:'evaluation'}[restored.ui?.tab]||restored.ui?.tab||'words');
    state.editorPositions=restored.ui?.editor_positions||{};
    setEditorZoom(restored.ui?.editor_zoom??100,{persist:false});
    await openFile(restored.ui?.file||'rules');
    const actualJob=await api('/api/em/status');
    showEMProgress(actualJob.status==='idle' && data.stored_em_progress ? data.stored_em_progress : actualJob);
    updateStats();renderProgress();switchTab(state.currentTab);
    if(actualJob.status==='running'){
      pipelineBusy(true,'Training EM…');beginEMPolling();
    }
  }
  async function openFile(key){
    // Notes is independent of the source editor: preserve its file, cursor,
    // scroll and pending changes while opening an always-on-top notebook.
    if(key==='notes')return window.SweetResearchNotes.open(state.projectPath);
    if(key==='collection_brief')return openCollectionBrief();
    // 066AF: a docked Notes.txt temporarily yields the central editor to
    // another file; it must NOT become floating unless the user chooses Float.
    if(state.activeFile===key){
      window.SweetResearchNotes?.hideDocked?.();
      return true;
    }
    // File selection is serialized. Do not let two asynchronous opens overwrite
    // each other or discard a draft during an automatic save.
    if(state.openFileBusy)return false;
    state.openFileBusy=true;
    try {
      if(!(await ensureSaved()))return false;
      window.SweetResearchNotes?.hideDocked?.();
      captureEditorPosition();
      closeFind();if(goLineController?.visible())goLineController.close('cancel');
      if(key.endsWith('_cfg')){
        state.config=await api('/api/config/'+encodeURIComponent(key));
        state.activeFile=key;
        state.configDraft=Object.fromEntries(state.config.fields.filter(f=>f.editable).map(f=>[f.name,deepCopy(f.value)]));
        state.file=null;
        $('editorView').hidden=true;$('configView').hidden=false;
        $('editorTextStatus').hidden=true;$('editorFormStatus').hidden=false;
        $('editorZoomControls').hidden=true;
        $('activeFileName').textContent=state.config.name;
        $('lineCounter').textContent='Form mode';
        $('configView').querySelector('.config-intro p').textContent=key==='corpus_cfg'?
          'Set coverage goals for existing GOLD words. These settings never generate words or transcriptions. For quick spelling requests, use the Example Requests tab. Hover over ⓘ for precise definitions.':
          'Edit project settings below. Hover over ⓘ for field explanations; changes are saved to the .cfg file.';
        renderConfigFields(state.config);
        resetEmHistory();
      }else{
        state.emConfigHistory=null;
        const file=await api('/api/file/'+encodeURIComponent(key));
        state.file=file;state.config=null;
        $('editorView').hidden=false;$('configView').hidden=true;
        $('editorTextStatus').hidden=false;$('editorFormStatus').hidden=true;
        $('editorZoomControls').hidden=false;
        $('activeFileName').textContent=file.name;
        $('sourceText').value=file.content;
        $('syntaxLabel').textContent=key==='rules'?'Rulipop · Declarative G2P rules':key==='corpus'?'Orthography ↔ GOLD phoneme tokens (TAB separated)':key==='exceptions'?'Lexical exceptions (TAB separated)':'UTF-8 phonological inventory';
        updateLineNumbers();resetUndo();
        restoreEditorPosition(key);
      }
      state.activeFile=key;
      $('emAssistantEditorShortcut').hidden=key!=='em_cfg';
      sortLastEditor='source';
      renderCharacterKeyboard();
      highlightActiveFile();setDirty(false);rememberWorkspaceUI();
      return true;
    }catch(err){toast('Cannot open file: '+err.message,true);return false;}
    finally{state.openFileBusy=false;}
  }
  // Save on file switch and immediately before operations that use disk data.
  // Never proceed when validation, write permissions or a SHA conflict prevents it.
  async function ensureSaved(){
    for(let attempt=0;attempt<3 && state.dirty;attempt++){
      if(!(await saveActive()))return false;
    }
    if(state.dirty){toast('The file changed while saving. Save again before continuing.',true);return false;}
    return true;
  }
  async function saveActive(){
    if(state.assistantLock)return !state.dirty;
    if(state.savePromise)return state.savePromise;
    if(!state.activeFile || !state.dirty)return true;
    const key=state.activeFile, revision=state.editRevision;
    const job=(async()=>{
      try {
        if(state.config){
          const changes={};
          for(const f of state.config.fields){
            if(!f.editable)continue;
            const v=state.configDraft[f.name];
            if(f.type==='number' && (v===null || !Number.isFinite(v) || (f.integer && !Number.isInteger(v))))throw new Error('Invalid number: '+f.name);
            if(JSON.stringify(v)!==JSON.stringify(f.value))changes[f.name]=deepCopy(v);
          }
          let semanticChanged=false;
          if(Object.keys(changes).length){
            const saved=await api('/api/config/'+key,{method:'PATCH',body:JSON.stringify({changes,expected_sha:state.config.sha})});
            semanticChanged=!!saved.semantic_changed;
          }
          const updated=await api('/api/config/'+encodeURIComponent(key));
          if(state.activeFile!==key)return false;
          state.config=updated;
          if(semanticChanged)markSnapshotOutdated(key);
          if(state.editRevision===revision){
            state.configDraft=Object.fromEntries(updated.fields.filter(f=>f.editable).map(f=>[f.name,deepCopy(f.value)]));
            renderConfigFields(updated);setDirty(false);
            if(key==='em_cfg')resetEmHistory();
          }
          if(key==='project_cfg'){
            // 066O: Project.cfg is saved on the server, but the header must
            // reflect the SAVED fields immediately; no reopen/reload required.
            // Do not use configDraft here: concurrent unsaved edits must not
            // be presented as persisted project metadata.
            const fieldValue=name=>updated.fields.find(f=>f.name===name)?.value;
            state.emptySymbol=fieldValue('EMPTY_SYMBOL')||'∅';
            const savedName=fieldValue('PROJECT_NAME');
            const savedLanguage=fieldValue('PROJECT_LANGUAGE');
            if(typeof savedName==='string')$('projectName').textContent=savedName;
            if(typeof savedLanguage==='string')$('projectInfo').textContent=
              savedLanguage+(state.temporary?' · Temporary workspace — Save Project As to keep':' · Project workspace');
          }
        }else{
          const content=$('sourceText').value;
          const response=await api('/api/file/'+key,{method:'PUT',body:JSON.stringify({content,expected_sha:state.file.sha})});
          if(state.activeFile!==key)return false;
          if(response.semantic_changed)markSnapshotOutdated(key);
          else if(key==='rules' && (state.ruleEvidence||state.ruleEvidenceLoading)){
            invalidateRuleEvidence();
            if(state.currentTab==='evaluation')void loadRuleEvidence(true);
          }
          state.file.sha=response.sha;state.file.content=content;
          if(state.editRevision===revision && $('sourceText').value===content)setDirty(false);
        }
        if((key==='phonemes'||key==='graphemes') && state.keyboardOpen)await loadCharacterKeyboard();
        toast(state.temporary?'Saved for this session only. Use File → Save Project As to keep it.':'Saved locally.');
        return true;
      }catch(err){toast('Could not save: '+err.message,true);return false;}
    })();
    state.savePromise=job;
    try{return await job;}finally{if(state.savePromise===job)state.savePromise=null;}
  }
  function applyResult(r) {
    state.evaluatingRules=false;
    state.evaluationFailed=false;
    state.result=r;
    invalidateRuleEvidence();
    state.resultOutdated=false;
    pendingSemanticUpdates.evaluation=false;
    state.pipelineError=null;
    state.history=r.history||state.history||[];
    updateStats();renderProgress();refreshActiveTabInPlace();
    // Evaluation errors deserve immediate attention, but a successful retry
    // dismisses only Diagnostics that was automatically opened for evaluation.
    // A drawer opened manually through View remains under the user's control.
    if(!r.valid)openDiagnosticsFor('evaluation');
    else closeResolvedDiagnostics('evaluation');
    markTabUpdated('evaluation');
    markTabUpdated('words');
    if(state.currentTab==='evaluation')void loadRuleEvidence(true);
  }
  function showPipelineError(message, code='GUI-E001', diagnostics=[]) {
    if(diagnostics.length){
      state.corpusValidation={valid:false,message:readableError(message),diagnostics};
      state.pipelineError=null;
    } else {
      state.pipelineError={severity:'ERROR',code,file:'SweetG2P',line:null,
        message:readableError(message),technical:String(message)};
    }
    markTabUpdated('words');
    refreshActiveTabInPlace();
    const source=code.startsWith('EM-')?'em':code==='CORPUS-E002'?'requests':code==='CORPUS-E001'?'corpus':'evaluation';
    openDiagnosticsFor(source);
  }
  async function run() {
    if(state.assistantLock)return;
    if (state.busy) return;
    if(!(await ensureSaved()))return;
    state.evaluatingRules=true;
    state.evaluationFailed=false;
    pipelineBusy(true,'Evaluating rules…'); $('evaluateRulesLabel').textContent='Evaluating…';
    updateStats();
    $('runStatus').textContent='Evaluating…'; $('runStatus').className='status-indicator';
    try { const r=await api('/api/run',{method:'POST'}); applyResult(r);
      // A workflow action never steals the user's current tab or scroll position.
      toast(r.valid ? `Evaluation complete: ${r.metrics.correct}/${r.metrics.gold} GOLD words exact.` : 'Rule validation failed; review diagnostics.',!r.valid);
    } catch(err) { state.evaluationFailed=true; toast('Evaluation failed. Review Diagnostics for details.',true); showPipelineError(err.message,'GUI-E001',err.diagnostics||[]); $('runStatus').textContent='Error'; $('runStatus').className='status-indicator bad'; }
    finally {state.evaluatingRules=false;pipelineBusy(false);$('evaluateRulesLabel').textContent='Evaluate Rules';}
  }
  function pipelineBusy(value, label='') {
    state.busy=value;state.discoveryRefreshControls?.();state.maintenanceRefreshControls?.();
    for(const id of ['runButton','validateCorpusButton','requestButton','emButton','exportMenuButton','exportG2PButton']) {
      const el=$(id);if(el)el.disabled=value;
    }
    if(value){$('runStatus').textContent=label||'Working…';$('runStatus').className='status-indicator';}
    else updateStats();
  }
  async function validateCorpus() {
    if(state.assistantLock)return;
    if(state.busy)return;
    if(!(await ensureSaved()))return;
    pipelineBusy(true,'Validating corpus…');
    try {
      const check=await api('/api/corpus/validate',{method:'POST'});
      state.corpusValidation=check;
      state.pipelineError=null;
      state.corpusValidationOutdated=false;
      markTabUpdated('words');
      refreshActiveTabInPlace();
      // Leave the active tab unchanged: the dismissible Diagnostics drawer
      // temporarily overlays it only when validation found blocking errors.
      if(!check.valid)openDiagnosticsFor('corpus');
      else closeResolvedDiagnostics('corpus');
      toast(check.valid?'Corpus valid. GOLD and inventory symbols checked.':`Corpus invalid: ${check.diagnostics?.length||1} error(s). Review Diagnostics or Corpus Words.`,!check.valid);
    } catch(err){toast('Corpus validation failed: '+err.message,true);showPipelineError(err.message,'CORPUS-E001');}
    finally{pipelineBusy(false);}
  }
  async function analyzeCorpus() {
    if(state.assistantLock)return;
    if(state.busy)return;
    if(!(await ensureSaved()))return;
    pipelineBusy(true,'Analyzing corpus…');
    try{
      const result=await api('/api/corpus/analyze',{method:'POST'});
      state.corpusAnalysis=result;
      pendingSemanticUpdates.requests=false;
      state.pipelineError=null;
      state.corpusAnalysisOutdated=false;
      // Request Examples updates every visible GOLD coverage result, including an
      // ad-hoc quick preview previously requested with Check GOLD examples.
      // Keep the form's selected sequence, position and target unchanged.
      const quickRefreshError=await refreshQuickCoverageAfterAnalysis();
      const advancedRefreshError=await refreshAdvancedCoverageAfterAnalysis();
      closeResolvedDiagnostics('requests');
      markTabUpdated('requests');
      refreshActiveTabInPlace();
      const previewError=quickRefreshError||advancedRefreshError;
      toast(previewError
        ? 'Corpus analysis updated, but a GOLD coverage preview could not be refreshed: '+readableError(previewError)
        : `Corpus checked: ${result.inventory_missing.length} inventory gaps and ${result.targeted_missing.length} targeted gaps.`, Boolean(previewError));
    }catch(err){toast('Corpus analysis blocked. Review Diagnostics.',true);showPipelineError(err.message,'CORPUS-E002',err.diagnostics||[]);}
    finally{pipelineBusy(false);}
  }
  async function refreshQuickCoverageAfterAnalysis() {
    const previous=state.quickCoveragePreview;
    if(!previous)return null; // Never create a request that the user did not preview.
    try {
      const current=await api('/api/coverage/preview',{
        method:'POST',body:JSON.stringify({graphemes:previous.sequence,
          position:previous.position,min_words:previous.min_words})
      });
      // A user may have changed the form while the async request was running.
      // Never replace a newer or deliberately cleared preview.
      if(state.quickCoveragePreview===previous)state.quickCoveragePreview=current;
      return null;
    } catch(err) {
      // Discard an invalid/stale preview rather than leaving incorrect counts.
      if(state.quickCoveragePreview===previous)state.quickCoveragePreview=null;
      return err.message||'Unknown coverage error';
    }
  }
  async function refreshAdvancedCoverageAfterAnalysis(){
    const previous=state.advancedCoveragePreview;
    if(!previous)return null;
    const token=state.advancedCoverageToken;
    try{
      const current=await api('/api/coverage/advanced/preview',{method:'POST',body:JSON.stringify(previous.case)});
      if(state.advancedCoveragePreview===previous && token===state.advancedCoverageToken){
        state.advancedCoveragePreview=current;
        renderAdvancedCoverageResult();
      }
      return null;
    }catch(err){
      if(state.advancedCoveragePreview===previous && token===state.advancedCoverageToken){
        state.advancedCoveragePreview=null;
        advancedCoverageFeedback('GOLD preview needs to be checked again: '+readableError(err.message),true);
      }
      return err.message;
    }
  }
  let emProgressTimer=null, emPollInFlight=false, emCompletedJob=null;
  function emNumber(value, decimals=6) {
    return typeof value==='number' && Number.isFinite(value) ?
      value.toLocaleString('en-US',{maximumFractionDigits:decimals}) : '—';
  }
  function showEMProgress(job) {
    const previous=state.emProgress;
    state.emProgress=job;
    const panel=$('emTrainingPanel');
    panel.hidden=!job || job.status==='idle';
    $('emTrainingEmpty').hidden=!panel.hidden;
    if(panel.hidden)return;
    // Keep the real progress and any error fully visible. A completed job gets a
    // one-line summary; the user can reopen its details without losing data.
    // Polling the same completed job must not undo the user's disclosure choice.
    if(job.status==='completed') {
      if(!previous || previous.status!=='completed' || previous.job_id!==job.job_id)panel.open=false;
    } else panel.open=true;
    panel.classList.toggle('completed',job.status==='completed');
    panel.classList.toggle('failed',job.status==='failed');
    const percent=Math.max(0,Math.min(100,Number(job.progress_percent)||0));
    $('emTrainingFill').style.width=percent+'%';
    $('emTrainingTrack').setAttribute('aria-valuenow',String(percent));
    const iter=Number(job.iteration)||0,total=Number(job.total_iterations)||0;
    const phase=job.phase||'preparing';
    $('emTrainingTitle').textContent=job.status==='completed'?'EM completed':job.status==='failed'?'EM training failed':'EM training in progress';
    const time=assistantDuration(job.elapsed_seconds??job.result?.elapsed_seconds);
    $('emTrainingCount').textContent=(job.status==='failed'?'Stopped':
      total?(job.status==='completed'?`${iter} / ${total} · ${emNumber(percent,1)}%`:`Iteration ${iter} / ${total} · ${emNumber(percent,1)}%`):'Preparing…')+(time?' · '+time:'');
    $('emTrainingCount').title=time?'Elapsed EM training time measured on the server. Includes preparation and model output.':'';
    $('emTrainingPhase').textContent=job.status==='failed'?readableError(job.error||job.message||'Training failed'):
      (job.message||(phase==='saving'?'Writing results…':'Preparing corpus…')) + (Number(job.workers)>0?` · ${Number(job.workers)} ${Number(job.workers)===1?'worker (sequential)':'workers (parallel)'}`:'');
    $('emTrainingLogZ').textContent=emNumber(job.sum_log_z);
    $('emTrainingDelta').textContent=emNumber(job.max_delta_p,8);
  }
  function stopEMPolling() {
    if(emProgressTimer!==null){clearInterval(emProgressTimer);emProgressTimer=null;}
  }
  async function pollEMProgress() {
    if(emPollInFlight)return;
    emPollInFlight=true;
    try{
      const job=await api('/api/em/status');
      showEMProgress(job);
      if(job.status==='running')return;
      stopEMPolling();
      pipelineBusy(false);
      if(job.job_id && job.job_id===emCompletedJob)return;
      emCompletedJob=job.job_id;
      if(job.status==='completed') {
        closeResolvedDiagnostics('em');
        state.pipelineError=null;
        state.mappingSearch='';state.mappingScope='either';state.mappingOperation='';state.mappingOffset=0;state.selectedMappings.clear();
        state.mappingProbOperator='gte';state.mappingProbThreshold='';state.mappingMinExpected='';
        state.mappingExcludeExisting=false;state.mappingSortMode='expected';state.mappingDraftFilters=null;
        await loadMappings();
        markTabUpdated('mappings');
        // Do not steal focus from another tab when background EM finishes.
        // Training does not steal focus; the EM Mappings tab owns this progress.
        state.emInputEdited=false;state.emStale=false;updateEMRetrainHint();
        const result=job.result||{};
        toast(`EM finished: ${result.candidates??job.candidates} candidate mappings from ${result.word_count??job.word_count} words in ${result.iterations??job.iteration} iterations.`);
      } else if(job.status==='failed') {
        toast('EM training failed. Review Diagnostics for details.',true);
        showPipelineError(job.error||job.message||'EM training failed','EM-E001');
      }
    }catch(err){
      // Keep polling: a transient network failure must not mark a running job as failed.
      console.warn('EM progress unavailable; retrying:',err);
    }finally{emPollInFlight=false;}
  }
  function beginEMPolling() {
    if(emProgressTimer!==null)return;
    emProgressTimer=setInterval(pollEMProgress,650);
    pollEMProgress();
  }
  async function trainEM() {
    if(state.assistantLock)return;
    if(state.busy)return;
    if(!(await ensureSaved()))return;
    pipelineBusy(true,'Training EM…');
    try{
      const job=await api('/api/em/start',{method:'POST'});
      showEMProgress(job);
      markTabUpdated('mappings');
      beginEMPolling();
    }catch(err){
      pipelineBusy(false);
      toast('EM training blocked. Review Diagnostics.',true);
      showPipelineError(err.message,'EM-E001',err.diagnostics||[]);
    }
  }
  function renderQuickCoverageForm(){
    const d=state.quickCoverageDraft;
    const options=['ANYWHERE','INITIAL','MEDIAL','FINAL'].map(x=>`<option value="${x}" ${d.position===x?'selected':''}>${({ANYWHERE:'Anywhere',INITIAL:'At the beginning',MEDIAL:'In the middle',FINAL:'At the end'})[x]}</option>`).join('');
    return `<section class="quick-coverage" aria-label="Optional spelling sequence lookup">
      <div class="quick-coverage-title"><strong>2. Find examples for a spelling sequence</strong><span>Optional lookup</span></div>
      <form id="quickCoverageForm" class="quick-coverage-form">
        <label>Spelling sequence<input class="field" name="sequence" type="search" maxlength="80" autocomplete="off" spellcheck="false" placeholder="e.g. zz" value="${escape(d.sequence)}" required></label>
        <label>Position<select class="field" name="position">${options}</select></label>
        <label>Target GOLD words<input class="field" name="min_words" type="number" min="1" max="10000" step="1" value="${escape(d.min_words)}" required title="Coverage goal: number of different GOLD words you want for this spelling sequence. Does not limit the examples found."></label>
        <div class="quick-coverage-actions"><button class="btn ghost advanced-coverage-launch" type="button" data-open-advanced="1" title="Add optional phoneme, position, and collection conditions">Advanced request…</button></div>
      </form><div class="small-print">Results update automatically as you type. Target GOLD words is a coverage goal, not a search limit. Tracking saves it in Corpus.cfg; it never generates GOLD.</div></section>`;
  }
  function renderQuickCoverageResult(){
    // 066AZ: retain only the coverage summary next to the search form.
    // GOLD examples now occupy their own permanent, scrollable workspace.
    const q=state.quickCoveragePreview;
    if(!q)return '';
    const message=q.missing?`Needs ${fmt(q.missing)} more distinct GOLD word(s).`:'Target met.';
    const action=q.already_tracked?`<span class="status-pill OK">Already tracked · target ${fmt(q.existing_target)}</span>`:`<button class="mini-btn" type="button" data-quick-track="1" ${state.quickCoverageBusy?'disabled':''}>Track this request</button>`;
    return `<section class="quick-preview" aria-live="polite"><div class="quick-preview-head"><strong>GOLD coverage: ${escape(q.sequence)}</strong><span class="status-pill ${q.missing?'WARNING':'OK'}">${fmt(q.words)} / ${fmt(q.min_words)} words</span></div>
      <div class="quick-preview-overview"><span>${escape(message)}</span>${action}</div>
    </section>`;
  }
  function renderQuickGoldWordsPanel(){
    const q=state.quickCoveragePreview;
    const count=Number(q?.words)||0;
    const examples=Array.isArray(q?.examples)?q.examples:[];
    const copyDisabled=!count || !q?.copy_tsv || state.busy || state.quickCoverageBusy;
    const rows=examples.map((entry,i)=>`<li class="quick-gold-row"><span class="quick-gold-number" aria-hidden="true">${i+1}</span><b class="quick-gold-word">${escape(entry.word)}</b><span class="quick-gold-phonemes">${escape(entry.gold)}</span></li>`).join('');
    const emptyMessage=!q?(state.quickCoverageBusy?'Searching GOLD examples…':String(state.quickCoverageDraft?.sequence||'').trim()?'No results yet.':'Type a spelling sequence to search the current GOLD corpus.'):
      !count?'No GOLD words match this spelling sequence.':'No GOLD examples to display.';
    return `<section class="quick-gold-workspace" role="region" aria-label="Matching GOLD words">
      <header class="quick-gold-workspace-head"><h3>Matching GOLD words (${fmt(count)})</h3>
        <div class="quick-gold-workspace-actions"><button type="button" class="mini-btn" data-copy-quick-gold="1" ${copyDisabled?'disabled':''} title="Copy every matching word and its GOLD pronunciation as tab-separated text, without row numbers">Copy GOLD examples (${fmt(count)})</button><span>All matches · TSV</span></div>
      </header>
      <ol class="quick-gold-list" aria-label="Numbered GOLD examples">${count && examples.length?rows:`<li class="quick-gold-empty" role="status">${escape(emptyMessage)}</li>`}</ol>
    </section>`;
  }
  async function copyQuickGoldExamples(){
    const q=state.quickCoveragePreview;
    if(!q || !q.words || !q.copy_tsv || state.busy || state.quickCoverageBusy)return;
    const data=q.copy_tsv;
    const copyFallback=()=>{
      const originalFocus=document.activeElement;
      const box=document.createElement('textarea');
      box.value=data;
      box.setAttribute('readonly','');
      box.style.cssText='position:fixed;left:-9999px;top:0;opacity:0;';
      document.body.appendChild(box);
      try{
        box.focus();box.select();
        if(!document.execCommand('copy'))throw new Error('Clipboard permission unavailable');
      }finally{
        box.remove();originalFocus?.focus?.({preventScroll:true});
      }
    };
    try{
      if(navigator.clipboard?.writeText){
        try{await navigator.clipboard.writeText(data);}
        catch(_){copyFallback();}
      }else copyFallback();
      toast(`Copied ${fmt(q.words)} GOLD word(s) as tab-separated text.`);
    }catch(error){toast('Cannot copy GOLD examples: '+readableError(error.message),true);}
  }
  // 066BA: live, debounced GOLD lookup. Search responses update only the
  // coverage summary and fixed list; never replace the focused search form.
  let quickCoverageSearchTimer=null;
  function cancelQuickCoverageSearchTimer(){
    if(quickCoverageSearchTimer!==null)clearTimeout(quickCoverageSearchTimer);
    quickCoverageSearchTimer=null;
  }
  function refreshQuickCoverageLiveView(){
    if(state.currentTab!=='requests')return;
    const toolbar=$('tabToolbar');
    toolbar?.querySelector('.quick-preview')?.remove();
    const summary=renderQuickCoverageResult();
    if(summary)toolbar?.insertAdjacentHTML('beforeend',summary);
    const content=$('tabContent');
    if(content){
      content.innerHTML=renderQuickGoldWordsPanel();
      content._quickGoldPreview=state.quickCoveragePreview;
    }
  }
  function scheduleQuickCoverageSearch(){
    cancelQuickCoverageSearchTimer();
    const sequence=String(state.quickCoverageDraft.sequence||'').trim();
    const minimum=Number(state.quickCoverageDraft.min_words);
    const valid=sequence && Number.isInteger(minimum) && minimum>=1 && minimum<=10000;
    state.quickCoverageBusy=Boolean(valid);
    refreshQuickCoverageLiveView();
    if(!valid)return;
    const token=state.quickCoverageToken;
    quickCoverageSearchTimer=setTimeout(()=>{
      quickCoverageSearchTimer=null;
      void previewQuickCoverage(token);
    },250);
  }
  function updateQuickCoverageDraft(target){
    if(!['sequence','position','min_words'].includes(target.name))return;
    if(String(state.quickCoverageDraft[target.name])===String(target.value))return;
    state.quickCoverageDraft[target.name]=target.value;
    ++state.quickCoverageToken; // Invalidate any older in-flight lookup.
    state.quickCoveragePreview=null;
    scheduleQuickCoverageSearch();
  }
  async function previewQuickCoverage(expectedToken=null){
    cancelQuickCoverageSearchTimer();
    const token=expectedToken===null ? ++state.quickCoverageToken : expectedToken;
    if(token!==state.quickCoverageToken)return;
    const project=state.projectPath;
    const d=state.quickCoverageDraft;
    const minimum=Number(d.min_words);
    const sequence=String(d.sequence||'').trim();
    if(!sequence){state.quickCoverageBusy=false;state.quickCoveragePreview=null;refreshQuickCoverageLiveView();return;}
    if(!Number.isInteger(minimum)||minimum<1||minimum>10000){
      state.quickCoverageBusy=false;refreshQuickCoverageLiveView();return;
    }
    if(state.busy){state.quickCoverageBusy=false;refreshQuickCoverageLiveView();return;}
    const request={graphemes:sequence,position:d.position,min_words:minimum};
    state.quickCoverageBusy=true;
    try{
      if(!(await ensureSaved()))return;
      if(token!==state.quickCoverageToken||project!==state.projectPath)return;
      const result=await api('/api/coverage/preview',{method:'POST',body:JSON.stringify(request)});
      // A late response must never replace the user's newer search.
      if(token!==state.quickCoverageToken||project!==state.projectPath)return;
      state.quickCoveragePreview=result;
    }catch(err){
      if(token===state.quickCoverageToken&&project===state.projectPath){
        toast('Cannot search GOLD examples: '+err.message,true);
        showPipelineError(err.message,'CORPUS-E007',err.diagnostics||[]);
      }
    }finally{
      if(token===state.quickCoverageToken&&project===state.projectPath){
        state.quickCoverageBusy=false;
        refreshQuickCoverageLiveView();
      }
    }
  }
  async function trackQuickCoverage(){
    const q=state.quickCoveragePreview;
    if(!q||q.already_tracked||state.quickCoverageBusy||state.busy)return;
    if(!(await ensureSaved()))return;
    state.quickCoverageBusy=true;
    try{
      const caseName=`Spelling ${q.sequence} (${q.position})`;
      const row={name:caseName,graphemes:q.sequence,grapheme_position:q.position,phonemes:'*',phoneme_position:'ANYWHERE',min_words:q.min_words,examples:[],request:`Collect real words containing ${q.sequence} (${q.position.toLowerCase()}) with reviewed GOLD transcriptions.`};
      const cases=[...q.cases,row];
      await api('/api/config/corpus_cfg',{method:'PATCH',body:JSON.stringify({changes:{TARGETED_COVERAGE_CASES:cases},expected_sha:q.config_sha})});
      if(state.activeFile==='corpus_cfg'&&!state.dirty){
        state.config=await api('/api/config/corpus_cfg');
        state.configDraft=Object.fromEntries(state.config.fields.filter(f=>f.editable).map(f=>[f.name,deepCopy(f.value)]));
        renderConfigFields(state.config);
      }
      q.already_tracked=true;q.existing_target=q.min_words;
      markSnapshotOutdated('corpus_cfg');
      toast(`Tracking sequence ${q.sequence}. The goal is saved in Corpus.cfg.`);
      await analyzeCorpus();
    }catch(err){toast('Could not track request: '+err.message,true);}
    finally{state.quickCoverageBusy=false;}
  }
  // 057C: Guided coverage requests remain OPTIONAL. Quick sequence lookup and
  // the original structured Corpus.cfg form continue to work unchanged.
  function advancedFormData(){
    const form=$('advancedCoverageForm');
    return {
      name:String(form.elements.namedItem('name').value||'').trim(),
      graphemes:String(form.elements.namedItem('graphemes').value||'').trim(),
      grapheme_position:form.elements.namedItem('grapheme_position').value,
      phonemes:String(form.elements.namedItem('phonemes').value||'').trim()||'*',
      phoneme_position:form.elements.namedItem('phoneme_position').value,
      min_words:Number(form.elements.namedItem('min_words').value),
      examples:String(form.elements.namedItem('examples').value||'').split(/\r?\n/).map(x=>x.trim()).filter(Boolean),
      request:String(form.elements.namedItem('request').value||'').trim(),
    };
  }
  function renderAdvancedCoverageResult(){
    const host=$('advancedCoverageResult'),p=state.advancedCoveragePreview;
    const track=$('advancedCoverageTrack');
    track.disabled=state.advancedCoverageBusy||!p;
    $('advancedCoverageCheck').disabled=state.advancedCoverageBusy;
    if(!p)return;
    const sample=p.examples.length?p.examples.map(x=>`<div class="quick-example"><b>${escape(x.word)}</b><span>${escape(x.gold)}</span></div>`).join(''):
      '<p class="quick-none">No matching GOLD words yet.</p>';
    const message=p.missing?`At least ${fmt(p.missing)} additional distinct GOLD word(s) are needed.`:'Collection target met.';
    host.innerHTML=`<div class="advanced-coverage-result-head"><b>${fmt(p.words)} / ${fmt(p.case.min_words)} GOLD words</b><span class="status-pill ${p.missing?'WARNING':'OK'}">${escape(message)}</span></div>
      <div class="small-print">Spelling candidates: ${fmt(p.spelling_words)} · Matching all conditions: ${fmt(p.words)}</div>
      <div class="advanced-coverage-samples">${sample}</div>
      <div class="small-print">${escape(p.note)}</div>`;
  }
  function clearAdvancedCoveragePreview(){
    ++state.advancedCoverageToken;
    state.advancedCoveragePreview=null;
    $('advancedCoverageTrack').disabled=true;
    $('advancedCoverageResult').textContent='Conditions changed. Select Check GOLD coverage again before tracking.';
  }
  function openAdvancedCoverage(){
    const dialog=$('advancedCoverageDialog'),form=$('advancedCoverageForm');
    if(!dialog)return;
    if(!form.dataset.initialized){
      const q=state.quickCoverageDraft;
      form.elements.namedItem('graphemes').value=q.sequence||'';
      form.elements.namedItem('grapheme_position').value=q.position||'ANYWHERE';
      form.elements.namedItem('min_words').value=q.min_words||3;
      if(q.sequence)form.elements.namedItem('name').value=`Advanced ${q.sequence} (${q.position||'ANYWHERE'})`;
      form.dataset.initialized='true';
    }
    if(typeof dialog.showModal==='function')dialog.showModal();
    else dialog.setAttribute('open','');
    form.elements.namedItem('graphemes').focus();
  }
  function closeAdvancedCoverage(){
    ++state.advancedCoverageToken;
    const dialog=$('advancedCoverageDialog');
    if(dialog?.open && typeof dialog.close==='function')dialog.close();
    else dialog?.removeAttribute('open');
  }
  function advancedCoverageFeedback(message,error=false){
    const host=$('advancedCoverageResult');
    host.innerHTML=`<span class="${error?'advanced-coverage-error':'small-print'}">${escape(message)}</span>`;
    $('advancedCoverageTrack').disabled=true;
  }
  async function previewAdvancedCoverage(){
    if(state.busy||state.advancedCoverageBusy)return;
    const data=advancedFormData();
    if(!data.graphemes || !data.name || !Number.isInteger(data.min_words) || data.min_words<1 || data.min_words>10000){
      advancedCoverageFeedback('Enter a spelling sequence, goal name and a valid number of GOLD words (1–10000).',true);return;
    }
    if(data.examples.length>30){advancedCoverageFeedback('Enter at most 30 illustrative words.',true);return;}
    if(!(await ensureSaved()))return;
    state.advancedCoverageBusy=true;
    const token=++state.advancedCoverageToken;
    $('advancedCoverageCheck').disabled=true;$('advancedCoverageTrack').disabled=true;
    $('advancedCoverageResult').textContent='Checking GOLD words…';
    try{
      const result=await api('/api/coverage/advanced/preview',{method:'POST',body:JSON.stringify(data)});
      if(token!==state.advancedCoverageToken)return;
      state.advancedCoveragePreview=result;
      renderAdvancedCoverageResult();
    }catch(err){if(token===state.advancedCoverageToken)advancedCoverageFeedback('Cannot preview goal: '+readableError(err.message),true);}
    finally{
      state.advancedCoverageBusy=false;
      if(token===state.advancedCoverageToken){$('advancedCoverageCheck').disabled=false;$('advancedCoverageTrack').disabled=!state.advancedCoveragePreview;}
    }
  }
  async function trackAdvancedCoverage(){
    const preview=state.advancedCoveragePreview;
    if(!preview||state.advancedCoverageBusy||state.busy)return;
    if(!(await ensureSaved()))return;
    state.advancedCoverageBusy=true;$('advancedCoverageTrack').disabled=true;
    const token=++state.advancedCoverageToken;
    try{
      const saved=await api('/api/coverage/advanced/track',{method:'POST',body:JSON.stringify({case:preview.case,
        expected_config_sha:preview.config_sha,expected_corpus_sha:preview.corpus_sha})});
      if(token!==state.advancedCoverageToken)return;
      state.advancedCoveragePreview=null;
      closeAdvancedCoverage();
      // Keep an open Corpus.cfg form synchronized rather than overwriting it.
      if(state.activeFile==='corpus_cfg'&&!state.dirty){
        state.config=await api('/api/config/corpus_cfg');
        state.configDraft=Object.fromEntries(state.config.fields.filter(f=>f.editable).map(f=>[f.name,deepCopy(f.value)]));
        renderConfigFields(state.config);
      }
      markSnapshotOutdated('corpus_cfg');
      toast(`Tracking advanced goal: ${saved.name}. Saved in Corpus.cfg.`);
      await analyzeCorpus();
    }catch(err){if(token===state.advancedCoverageToken)advancedCoverageFeedback('Could not track goal: '+readableError(err.message)+'. Check coverage again if files changed.',true);}
    finally{state.advancedCoverageBusy=false;}
  }
  function setupAdvancedCoverage(){
    const form=$('advancedCoverageForm'),dialog=$('advancedCoverageDialog');
    if(!form||!dialog)return;
    const phone=form.elements.namedItem('phonemes'),position=form.elements.namedItem('phoneme_position');
    const syncPhonemePosition=()=>{
      const restricted=Boolean(phone.value.trim() && phone.value.trim()!=='*');
      if(!restricted)position.value='ANYWHERE';
      position.disabled=!restricted;
      position.title=restricted?'Position of the phoneme sequence in GOLD.':'Add a phoneme sequence to choose its position.';
    };
    phone.addEventListener('input',syncPhonemePosition);
    syncPhonemePosition();
    form.addEventListener('input',clearAdvancedCoveragePreview);
    form.addEventListener('change',clearAdvancedCoveragePreview);
    form.addEventListener('submit',e=>{e.preventDefault();previewAdvancedCoverage();});
    $('advancedCoverageTrack').addEventListener('click',trackAdvancedCoverage);
    $('advancedCoverageCancel').addEventListener('click',closeAdvancedCoverage);
    $('advancedCoverageClose').addEventListener('click',closeAdvancedCoverage);
    dialog.addEventListener('close',()=>{++state.advancedCoverageToken;});
  }
  // 057B-1: The same compact validation status appears in Corpus Words and
  // Example Requests. Green is reserved for a CURRENT successful check.
  function compactCorpusValidation(){
    const v=state.corpusValidation;
    if(!v)return '';
    const stale=state.corpusValidationOutdated;
    const kind=stale?'outdated':v.valid?'pass':'error';
    const label=stale?`Previous validation: ${v.valid?'PASS':'ERROR'} · Outdated`:
      `Corpus validation: ${v.valid?'PASS':'ERROR'}`;
    const explanation=stale?'Files changed. Run Validate Corpus to check again.':
      v.valid?'GOLD corpus validated successfully.':'Review Diagnostics and correct the GOLD errors.';
    return `<section class="corpus-validation-compact ${kind}" aria-label="Corpus validation status">
      <span class="corpus-validation-symbol" aria-hidden="true">${kind==='pass'?'✓':kind==='outdated'?'◷':'!'}</span>
      <span class="corpus-validation-label">${escape(label)}</span>${!stale&&assistantDuration(v.elapsed_seconds)?`<span class="evaluation-elapsed" title="Server time for Validate Corpus">${assistantDuration(v.elapsed_seconds)}</span>`: ''}
      <details class="corpus-validation-details"><summary title="Show corpus validation details">Details</summary>
        <div class="corpus-validation-more">${escape(explanation)}
          ${v.advice?`<p>${escape(v.advice)}</p>`:''}
          ${v.summary?`<pre>${escape(v.summary)}</pre>`:''}
        </div>
      </details>
    </section>`;
  }
  // Only the evidence ROWS belong to the scroller. Its title, totals, search
  // and status are always inside the stationary requests toolbar.
  function ruleEvidencePanel(report){
    if(!report)return `<section class="rule-evidence-heading-fixed"><h3>Rulipop rule evidence</h3><p class="small-print">Rule applications become available after Evaluate Rules. Evidence can be consulted without Request Examples.</p></section>`;
    if(!report.available)return `<section class="rule-evidence-heading-fixed"><h3>Rulipop rule evidence</h3><div class="small-print">${escape(report.reason||'Rule evidence is unavailable.')}</div></section>`;
    const totals=report.counts||{};
    return `<section class="rule-evidence-heading-fixed">
      <div class="rule-evidence-heading"><h3>Rulipop rule evidence</h3><span class="status-pill ${report.observed_available?'OK':'INFO'}">${report.observed_available?'Rule usage measured':'Run Evaluate Rules to measure usage'}</span></div>
      <div class="rule-evidence-totals"><span><b>${fmt(report.total_rules)}</b> rules</span><span><b>${fmt(totals['no-input']||0)}</b> missing grapheme</span><span><b>${fmt(totals['no-context']||0)}</b> context not found</span><span><b>${fmt(totals['not-applied']||0)}</b> not applied</span><span><b>${fmt(totals.observed||0)}</b> applied</span><span title="Supporting only. Applied rules with support are counted under Applied."><b>${fmt(totals.supporting||0)}</b> supporting</span>${report.mixed_rules?`<span>${fmt(report.mixed_rules)} applied with support</span>`:''}</div>
      <div class="rule-evidence-controls"><label for="ruleEvidenceFilter">Show</label><select class="field" id="ruleEvidenceFilter"><option value="all">All instructions</option><option value="no-input">Missing grapheme</option><option value="no-context">Context not found</option><option value="supporting">Supporting</option><option value="with-support">Any support (including Applied)</option><option value="not-applied">Not applied</option><option value="not-evaluated">Not measured yet</option><option value="observed">Applied</option><option value="constraint">FORBID</option></select><input class="field" id="ruleEvidenceSearch" type="search" maxlength="4000" aria-label="Find Rulipop rule" placeholder="Find rule, input or line…" value="${escape(state.ruleEvidenceSearch)}"></div>
      <div class="rule-evidence-count" id="ruleEvidenceCount"></div>
      <div class="rule-evidence-pager" id="ruleEvidencePager" aria-label="Rulipop rule evidence pages"></div>
      <details class="rule-evidence-explainer"><summary>What do these statuses mean?</summary>
        <dl class="rule-evidence-definitions">
          <dt>All instructions</dt>
          <dd>Shows every Rulipop instruction, regardless of its status.</dd>
          <dt>Missing grapheme</dt>
          <dd>The rule's grapheme sequence does not appear in any GOLD word.</dd>
          <dt>Context not found</dt>
          <dd>The grapheme sequence appears in GOLD, but never in the required context.</dd>
          <dt>Supporting</dt>
          <dd>No direct applications. At a recorded position, removing this rule from the local decision would expose a conflicting output. Any support also includes Applied rules with this role.</dd>
          <dt>Not applied</dt>
          <dd>The grapheme sequence and context match GOLD words, but the rule was never applied directly and no local conflict prevention was found. This alone cannot establish redundancy.</dd>
          <dt>Not measured yet</dt>
          <dd>Matching GOLD words exist, but rule applications have not been measured yet. <strong>Run Evaluate Rules to update this status.</strong></dd>
          <dt>Applied</dt>
          <dd>The rule was applied at least once. It may also prevent conflicts elsewhere. This does not guarantee a correct pronunciation.</dd>
          <dt>FORBID</dt>
          <dd>This instruction blocks a grapheme-to-phoneme mapping. It does not produce phonemes.</dd>
        </dl>
        <p class="rule-evidence-explainer-note">Context matches are candidate GOLD words, not verified mappings or proof of a correct phoneme correspondence.</p>
        <p class="rule-evidence-explainer-note">${escape(report.observed_note||'')}</p>
      </details>
    </section>`;
  }
  function renderRuleEvidenceList(){
    // Evidence belongs to Rule Evaluation; never reuse the legacy requests snapshot.
    // During project restoration, the live evidence header may not exist yet.
    const host=$('ruleEvidenceList'),report=state.ruleEvidence;
    if(!host||!report?.available)return;
    const previousScroll=host.scrollTop,paging=report.paging;
    const countLabel=$('ruleEvidenceCount'),pager=$('ruleEvidencePager');
    if(!countLabel)return;
    if(paging && (state.ruleEvidenceLoading||state.ruleEvidenceError||
        paging.status!==state.ruleEvidenceFilter||paging.search!==state.ruleEvidenceSearch||
        paging.page!==state.ruleEvidencePage)){
      countLabel.textContent=state.ruleEvidenceError?'Rule evidence unavailable':'Loading matching instructions…';
      if(pager)pager.innerHTML='';
      host.innerHTML=state.ruleEvidenceError
        ? '<div class="rule-evidence-message warning">'+escape(state.ruleEvidenceError)+'</div>'
        : '<div class="rule-evidence-message" role="status">Loading Rulipop rule evidence…</div>';
      return;
    }
    const needle=state.ruleEvidenceSearch.trim().toLocaleLowerCase();
    // New servers filter/page the entire report. Legacy responses are still
    // rendered locally, with identical labels, counts and numbered cards.
    const filtered=paging?(report.rules||[]):(report.rules||[]).filter(r=>(state.ruleEvidenceFilter==='all'||r.status===state.ruleEvidenceFilter||(state.ruleEvidenceFilter==='with-support'&&r.supporting_applications>0)) &&
      (!needle||(`${r.line} ${r.instruction} ${r.input}`).toLocaleLowerCase().includes(needle)));
    const labels={'no-input':'Missing grapheme','no-context':'Context not found','not-evaluated':'Not measured yet','observed':'Applied',supporting:'Supporting','not-applied':'Not applied','constraint':'FORBID'};
    const classes={observed:'OK',supporting:'INFO','no-input':'WARNING','no-context':'WARNING','not-applied':'WARNING','not-evaluated':'INFO',constraint:'INFO'};
    // 066R: paginate the FULL filtered rule list instead of discarding all
    // instructions after the first 150. Numbering is within the current query.
    const pageSize=paging?.page_size||50;
    const total=paging?.matched??filtered.length;
    const pages=paging?.pages??Math.max(1,Math.ceil(total/pageSize));
    const requested=Number(state.ruleEvidencePage)||1;
    const page=paging?.page??Math.max(1,Math.min(pages,Math.floor(requested)));
    state.ruleEvidencePage=page;
    const start=(page-1)*pageSize;
    const end=Math.min(start+pageSize,total);
    countLabel.textContent=total?`${total} matching instruction(s) · showing ${start+1}–${end} of ${total}`:'0 matching instructions';
    if(pager){
      pager.innerHTML=`<button class="mini-btn" type="button" data-rule-page="first" ${page===1?'disabled':''}>« First</button>
        <button class="mini-btn" type="button" data-rule-page="previous" ${page===1?'disabled':''}>‹ Previous</button>
        <form id="ruleEvidencePageForm" class="rule-evidence-page-form"><label for="ruleEvidencePageInput">Page</label>
          <input id="ruleEvidencePageInput" class="field" type="number" min="1" max="${pages}" step="1" value="${page}" aria-label="Rulipop rule evidence page number">
          <span>of ${pages}</span><button class="mini-btn" type="submit">Go</button></form>
        <button class="mini-btn" type="button" data-rule-page="next" ${page===pages?'disabled':''}>Next ›</button>
        <button class="mini-btn" type="button" data-rule-page="last" ${page===pages?'disabled':''}>Last »</button>`;
    }
    host.innerHTML=(paging?filtered:filtered.slice(start,end)).map((r,index)=>{
      const examples=(r.candidate_examples||[]).map(x=>`${escape(x.word)} <span class="muted">/ ${escape(x.gold)}</span>`).join(' · ');
      const contextNote=r.status==='no-context'?`${r.input_words} GOLD word(s) contain the input, but none match the complete Rulipop context.`:
        r.status==='no-input'?'No GOLD word contains this input sequence.':
        `${r.candidate_words} distinct GOLD word(s) match this input and context.`;
      const actual=r.kind==='FORBID'?'Constraint: no use counter is expected.':
        r.applications===null?'Direct applications: not measured for the current rules.':
        `Direct applications: ${r.applications} across ${r.applied_words} GOLD word(s).`;
      const query=state.ruleEvidenceSpelling;
      const queryShown=query && query.line===r.line && query.input===r.input;
      // 066AX: present all matching GOLD spellings as readable, independent
      // rows. The bounded list stays scrollable without expanding the rule card
      // into hundreds of screenfuls; this query still measures spelling only.
      const spellingWords=queryShown&&query.result?.examples?.length
        ? `<ul class="rule-spelling-word-list" aria-label="GOLD words containing the grapheme sequence">${query.result.examples.map(x=>`<li>${escape(x.word)}</li>`).join('')}</ul>`
        : '';
      const inline=queryShown?(query.loading?`<div class="rule-spelling-result" role="status">Checking GOLD words for ${escape(r.input)}…</div>`:
        query.error?`<div class="rule-spelling-result" role="status">${escape(query.error)}</div>`:
        query.result?`<div class="rule-spelling-result"><strong>Spelling-only GOLD: ${fmt(query.result.words)} word(s) contain ${escape(query.input)}.</strong><div class="rule-spelling-explanation">This lookup ignores the rule's Rulipop context and does not measure rule applications.</div>${spellingWords}</div>`:'') : '';
      return `<article class="rule-evidence-item" data-line="${r.line}"><div class="rule-evidence-line"><code><span class="rule-evidence-index">#${start+index+1}</span> · Line ${r.line} · ${escape(r.instruction)}</code><span class="status-pill ${classes[r.status]||'INFO'}">${escape(labels[r.status]||r.status)}</span></div>
        <div>${escape(contextNote)} <span class="muted">${escape(actual)}</span></div>
        ${r.supporting_applications!=null?`<div>Supporting applications: ${fmt(r.supporting_applications)} across ${fmt(r.supported_words)} GOLD word(s).</div>`:''}
        ${r.supporting_examples?.length?`<details class="rule-support"><summary>Conflict prevention examples (${r.supporting_examples.length})</summary>${r.supporting_examples.map(e=>`<div><b>${escape(e.word)}</b> · position ${escape(e.position)} · selected line ${escape(e.selected)} · conflicting line(s) without this support: ${escape(e.rivals.join(', '))}</div>`).join('')}</details>`:''}
        ${examples?`<div class="small-print">Matching GOLD: ${examples}</div>`:''}
        ${r.applied_examples?.length?`<div class="small-print">Applied in: ${r.applied_examples.map(escape).join(', ')}</div>`:''}
        <button class="mini-btn" type="button" data-evidence-input="${escape(r.input)}" aria-expanded="${queryShown?'true':'false'}" title="Compare spelling-only GOLD examples without applying the full Rulipop context.">${queryShown?'Hide spelling-only GOLD words':'Show spelling-only GOLD words'}</button>${inline}
      </article>`;
    }).join('')||'<div class="empty">No Rulipop instructions match these filters.</div>';
    host.scrollTop=Number.isFinite(state.ruleEvidenceScrollTop)?state.ruleEvidenceScrollTop:previousScroll;
  }
  function navigateRuleEvidencePage(target){
    const report=state.ruleEvidence;
    if(!report?.available)return;
    const paging=report.paging;
    if(paging && state.ruleEvidenceLoading)return;
    const needle=state.ruleEvidenceSearch.trim().toLocaleLowerCase();
    const total=paging?.matched??(report.rules||[]).filter(r=>(state.ruleEvidenceFilter==='all'||r.status===state.ruleEvidenceFilter||(state.ruleEvidenceFilter==='with-support'&&r.supporting_applications>0))&&
      (!needle||(`${r.line} ${r.instruction} ${r.input}`).toLocaleLowerCase().includes(needle))).length;
    const pages=paging?.pages??Math.max(1,Math.ceil(total/50));
    let page=state.ruleEvidencePage||1;
    if(target==='first')page=1;
    else if(target==='previous')page--;
    else if(target==='next')page++;
    else if(target==='last')page=pages;
    else page=Number(target);
    if(!Number.isFinite(page))return;
    state.ruleEvidencePage=Math.max(1,Math.min(pages,Math.trunc(page)));
    state.ruleEvidenceScrollTop=0;
    if(paging)requestRuleEvidencePage();
    else renderRuleEvidenceList();
  }
  async function copyMissingPhonemes(){
    if(!state.corpusAnalysis || state.busy)return;
    const phonemes=(state.corpusAnalysis.inventory_missing||[])
      .filter(item=>item.type==='F').map(item=>String(item.symbol));
    if(!phonemes.length){toast('No missing phonemes to copy.');return;}
    const content=phonemes.join('\n');
    const copyFallback=()=>{
      const originalFocus=document.activeElement;
      const box=document.createElement('textarea');
      box.value=content;box.readOnly=true;
      box.style.cssText='position:fixed;left:-9999px;top:0;opacity:0;';
      document.body.appendChild(box);
      try{box.focus();box.select();if(!document.execCommand('copy'))throw new Error('Clipboard permission unavailable');}
      finally{box.remove();originalFocus?.focus?.({preventScroll:true});}
    };
    try{
      if(navigator.clipboard?.writeText){try{await navigator.clipboard.writeText(content);}catch(_){copyFallback();}}
      else copyFallback();
      toast(`Copied ${phonemes.length} missing phoneme(s), one per line.`);
    }catch(error){toast('Cannot copy missing phonemes: '+readableError(error.message),true);}
  }
  // 066T: the collection brief summarizes BOTH inventory gaps and the user's
  // tracked goals. It is an explicit, portable, read-only generated snapshot.
  function collectionBriefActions(){
    const label=state.collectionBriefExists?'Update Collection Brief':'Generate Collection Brief';
    const busy=state.collectionBriefBusy?'disabled':'';
    return `<div class="collection-brief-actions">
      <button type="button" class="mini-btn primary" data-generate-collection-brief="1" ${busy} title="Recheck GOLD and regenerate project/Collection_Brief.md">${state.collectionBriefBusy?'Generating…':label}</button>
      ${state.collectionBriefExists?`<button type="button" class="mini-btn" data-open-collection-brief="1">Open Brief</button><button type="button" class="mini-btn" data-copy-collection-brief="1">Copy Brief</button>`:''}
    </div>`;
  }
  function closeCollectionBrief(){
    const dlg=$('collectionBriefDialog');
    if(dlg?.open)dlg.close();
  }
  // 066U: Render the generated Markdown as safe HTML. No remote scripts,
  // Markdown dependencies or executable HTML from corpus/project names.
  function collectionBriefInline(markdown){
    const source=String(markdown||'');
    let out='';let i=0;
    while(i<source.length){
      const ch=source[i];
      // The report generator escapes literal underscores etc. in project names.
      if(ch==='\\'&&i+1<source.length&&/[\\`*_{}\[\]<>|#]/.test(source[i+1])){
        out+=escape(source[i+1]);i+=2;continue;
      }
      if(ch==='`'){
        let j=i+1;
        while(j<source.length){if(source[j]==='\\'&&j+1<source.length){j+=2;continue;}
          if(source[j]==='`')break;
          j++;
        }
        if(j<source.length){
          const contents=source.slice(i+1,j).replace(/\\([\\`*_{}\[\]<>|#])/g,'$1');
          out+='<code>'+escape(contents)+'</code>';i=j+1;continue;
        }
      }
      if(source.startsWith('**',i)){
        const j=source.indexOf('**',i+2);
        if(j>=0){out+='<strong>'+collectionBriefInline(source.slice(i+2,j))+'</strong>';i=j+2;continue;}
      }
      out+=escape(ch);i++;
    }
    return out;
  }
  function renderCollectionBriefMarkdown(source){
    // Generated reports contain only headings, paragraphs, nested bullet lists,
    // bold emphasis, inline code and horizontal rules. Unsupported syntax stays
    // readable as escaped text. Raw HTML/comments never become active HTML.
    const lines=String(source||'').replace(/\r\n?/g,'\n').split('\n');
    const out=[];let i=0;
    const bullet=(line)=>/^( *)(?:- )(.+)$/.exec(line);
    function parseList(indent){
      out.push('<ul>');
      while(i<lines.length){
        const found=bullet(lines[i]);
        if(!found||found[1].length!==indent)break;
        i++;out.push('<li>'+collectionBriefInline(found[2]));
        // A nested list belongs to the current list item, not a new paragraph.
        while(i<lines.length){
          const nested=bullet(lines[i]);
          if(!nested||nested[1].length<=indent)break;
          parseList(nested[1].length);
        }
        out.push('</li>');
      }
      out.push('</ul>');
    }
    while(i<lines.length){
      const line=lines[i];
      if(!line.trim()){i++;continue;}
      if(/^\s*<!--(?:.|\n)*?-->\s*$/.test(line)){i++;continue;}
      if(/^\s*(?:---|\*\*\*|___)\s*$/.test(line)){out.push('<hr>');i++;continue;}
      const h=/^(#{1,6})\s+(.+)$/.exec(line);
      if(h){const level=h[1].length;out.push('<h'+level+'>'+collectionBriefInline(h[2])+'</h'+level+'>');i++;continue;}
      const list=bullet(line);
      if(list){parseList(list[1].length);continue;}
      const paragraph=[];
      while(i<lines.length&&lines[i].trim()&&
            !/^(#{1,6})\s+/.test(lines[i])&&
            !/^\s*(?:---|\*\*\*|___)\s*$/.test(lines[i])&&
            !bullet(lines[i])&&
            !/^\s*<!--/.test(lines[i])){
        paragraph.push(lines[i].trim());i++;
      }
      if(paragraph.length){
        // The four report metadata fields are separate lines in Markdown.
        // Make them individually scannable instead of merging into one run-on paragraph.
        const meta=/^\*\*(?:Project|Language|Generated \(UTC\)|GOLD corpus):\*\*/;
        if(paragraph.every(line=>meta.test(line))){
          out.push('<div class="collection-brief-metadata">'+paragraph.map(line=>
            '<div>'+collectionBriefInline(line)+'</div>').join('')+'</div>');
        }else out.push('<p>'+collectionBriefInline(paragraph.join(' '))+'</p>');
      }else i++;
    }
    return out.join('\n');
  }
  function setCollectionBriefView(view){
    const source=view==='source';
    const preview=$('collectionBriefPreview'),raw=$('collectionBriefText');
    preview.hidden=source;raw.hidden=!source;
    $('collectionBriefViewPreview').classList.toggle('active',!source);
    $('collectionBriefViewSource').classList.toggle('active',source);
    $('collectionBriefViewPreview').setAttribute('aria-pressed',String(!source));
    $('collectionBriefViewSource').setAttribute('aria-pressed',String(source));
    if(source){raw.focus({preventScroll:true});raw.setSelectionRange(0,0);}
    else{preview.focus({preventScroll:true});}
  }
  function selectCollectionBrief(){
    const raw=$('collectionBriefText'),preview=$('collectionBriefPreview');
    if(!raw.hidden){raw.focus({preventScroll:true});raw.select();return;}
    preview.focus({preventScroll:true});
    const range=document.createRange();range.selectNodeContents(preview);
    const selection=window.getSelection();selection.removeAllRanges();selection.addRange(range);
  }
  function showCollectionBrief(content){
    const dlg=$('collectionBriefDialog');
    $('collectionBriefText').value=content;
    $('collectionBriefPreview').innerHTML=renderCollectionBriefMarkdown(content);
    $('collectionBriefCopyStatus').textContent='';
    if(!dlg.open)dlg.showModal();
    setCollectionBriefView('preview');
  }
  async function openCollectionBrief(){
    const project=state.projectPath;
    try{
      const data=await api('/api/collection-brief');
      if(project!==state.projectPath)return;
      showCollectionBrief(data.content);
    }catch(error){toast('Cannot open collection brief: '+readableError(error.message),true);}
  }
  async function copyBriefText(text){
    if(navigator.clipboard?.writeText){
      try{await navigator.clipboard.writeText(text);return true;}
      catch(_){/* Some desktop browsers reject the async clipboard API. */}
    }
    const focus=document.activeElement;
    const t=document.createElement('textarea');
    t.value=text;t.readOnly=true;
    t.style.cssText='position:fixed;left:-9999px;top:0;opacity:0;';
    document.body.appendChild(t);
    t.focus({preventScroll:true});t.select();
    try{
      if(!document.execCommand('copy'))throw new Error('Clipboard unavailable');
    }finally{
      t.remove();focus?.focus?.({preventScroll:true});
    }
    return true;
  }
  function collectionBriefPlainText(markdown){
    const scratch=document.createElement('div');
    scratch.className='collection-brief-preview';
    scratch.style.cssText='position:fixed;left:-9999px;top:0;width:760px;';
    scratch.innerHTML=renderCollectionBriefMarkdown(markdown);
    document.body.appendChild(scratch);
    try{return scratch.innerText||scratch.textContent||'';}
    finally{scratch.remove();}
  }
  async function copyCollectionBrief(){
    const project=state.projectPath;
    try{
      const data=await api('/api/collection-brief');
      if(project!==state.projectPath)return;
      await copyBriefText(collectionBriefPlainText(data.content));
      toast('Readable collection brief copied, ready to share.');
    }catch(error){toast('Cannot copy collection brief: '+readableError(error.message),true);}
  }
  async function generateCollectionBrief(){
    if(state.collectionBriefBusy||state.busy)return;
    if(!(await ensureSaved()))return;
    const project=state.projectPath;
    state.collectionBriefBusy=true;
    if(state.currentTab==='requests')renderRequests();
    try{
      const result=await api('/api/collection-brief/generate',{
        method:'POST',body:JSON.stringify({project}),
      });
      if(project!==state.projectPath)return;
      state.corpusAnalysis=result.report;
      pendingSemanticUpdates.requests=false;
      state.corpusAnalysisOutdated=false;
      state.pipelineError=null;
      showFileTree(result.file_tree);highlightActiveFile();
      closeResolvedDiagnostics('requests');markTabUpdated('requests');
      showCollectionBrief(result.content);
      toast('Collection_Brief.md generated from current GOLD and tracked goals.');
    }catch(error){
      toast('Cannot generate collection brief: '+readableError(error.message),true);
    }finally{
      state.collectionBriefBusy=false;
      if(state.currentTab==='requests')renderRequests();
    }
  }
  // 066V: download the exact Markdown snapshot already displayed in the
  // read-only viewer. This is a standalone .md file, not a project export;
  // never regenerate or alter GOLD/Corpus.cfg as a side effect.
  function downloadCollectionBriefMarkdown(){
    const markdown=$('collectionBriefText').value;
    if(!markdown){$('collectionBriefCopyStatus').textContent='No collection brief to download.';return;}
    const blob=new Blob([markdown],{type:'text/markdown;charset=utf-8'});
    const objectUrl=URL.createObjectURL(blob);
    const link=document.createElement('a');
    link.href=objectUrl;
    link.download='Collection_Brief.md';
    link.style.display='none';
    document.body.appendChild(link);
    try{
      link.click();
      $('collectionBriefCopyStatus').textContent='Collection_Brief.md download requested.';
    }finally{
      link.remove();
      // Browsers process downloads asynchronously; do not revoke immediately.
      window.setTimeout(()=>URL.revokeObjectURL(objectUrl),15000);
    }
  }
  function setupCollectionBrief(){
    $('collectionBriefClose').addEventListener('click',closeCollectionBrief);
    $('collectionBriefDone').addEventListener('click',closeCollectionBrief);
    $('collectionBriefViewPreview').addEventListener('click',()=>setCollectionBriefView('preview'));
    $('collectionBriefViewSource').addEventListener('click',()=>setCollectionBriefView('source'));
    $('collectionBriefSelect').addEventListener('click',selectCollectionBrief);
    // Ctrl+A selects just the report when focus is on the rendered preview.
    $('collectionBriefPreview').addEventListener('keydown',event=>{
      if((event.ctrlKey||event.metaKey)&&event.key.toLowerCase()==='a'){
        event.preventDefault();selectCollectionBrief();
      }
    });
    $('collectionBriefCopy').addEventListener('click',async()=>{
      try{
        // Readable text, without Markdown markers. Source remains available
        // from the adjacent Copy Markdown button and the project file.
        await copyBriefText(collectionBriefPlainText($('collectionBriefText').value));
        $('collectionBriefCopyStatus').textContent='Readable text copied.';
      }catch(error){
        $('collectionBriefCopyStatus').textContent='Select the report and press Ctrl+C.';
      }
    });
    $('collectionBriefCopyMarkdown').addEventListener('click',async()=>{
      try{
        await copyBriefText($('collectionBriefText').value);
        $('collectionBriefCopyStatus').textContent='Markdown source copied.';
      }catch(error){
        $('collectionBriefCopyStatus').textContent='Select Markdown source and press Ctrl+C.';
      }
    });
    $('collectionBriefDownload').addEventListener('click',downloadCollectionBriefMarkdown);
    $('collectionBriefDialog').addEventListener('close',()=>{$('collectionBriefCopyStatus').textContent='';});
  }
  // 065: collection needs are the primary output of Example Requests. Keep
  // this overview immediately visible; rule evidence retains its own scroller.
  function renderCollectionNeeds(report){
    if(!report)return `<section class="collection-needs" aria-label="Example collection needs">
      <div class="collection-needs-heading"><h3>1. Example collection needs</h3><span class="status-pill INFO">Not analyzed</span>${collectionBriefActions()}</div>
      <p class="collection-needs-intro">Run <b>Request Examples</b> to identify gaps in the current GOLD corpus.</p></section>`;
    const inv=report.inventory_missing||[];
    const missingPhonemes=inv.filter(item=>item.type==='F').length;
    const cases=report.targeted_missing||[];
    const allCases=report.targeted_all||[];
    const total=Number(report.targeted_total)||0;
    const pending=inv.length+cases.length;
    const stale=state.corpusAnalysisOutdated;
    const label=stale?'Previous analysis':pending?'Examples needed':allCases.length?'All current goals met':'No gaps detected';
    const status=stale?'WARNING':pending?'WARNING':'OK';
    const inventoryRows=inv.map(x=>`<div class="collection-gap-row"><strong>${escape(x.type==='G'?'Grapheme':x.type==='F'?'Phoneme':x.type==='P'?'Orthographic pattern':'Inventory item')}: ${escape(x.symbol)}</strong><span>${fmt(x.words)} / ${fmt(x.target)} GOLD words · ${fmt(x.missing)} more needed</span></div>`).join('');
    const targetedRows=allCases.map(x=>`<div class="request-secondary-item"><b>${escape(x.name)}</b> <span class="status-pill ${Number(x.missing)>0?'WARNING':'OK'}">${Number(x.missing)>0?'Needs examples':'Goal met'}</span><div>${escape(x.graphemes)} · ${escape(x.grapheme_position)} · ${fmt(x.words)} / ${fmt(x.target)} GOLD words</div>${x.corpus_examples?`<div class="small-print">Existing: ${escape(x.corpus_examples)}</div>`:''}</div>`).join('');
    const goalHint=allCases.length===1?`<span class="collection-single-goal">${escape(allCases[0].name)} · ${fmt(allCases[0].words)} / ${fmt(allCases[0].target)} GOLD</span>`:
      allCases.length?`<span class="collection-single-goal">${fmt(cases.length)} of ${fmt(allCases.length)} still need examples</span>`:
      '<span class="collection-single-goal">No goals tracked yet</span>';
    return `<section class="collection-needs${stale?' outdated':''}" aria-label="Example collection needs">
      <div class="collection-needs-heading"><h3>1. Example collection needs</h3><span class="status-pill ${status}">${label}</span>${!stale&&assistantDuration(report.elapsed_seconds)?`<span class="evaluation-elapsed" title="Server time for Request Examples; optional refreshed previews are separate">${assistantDuration(report.elapsed_seconds)}</span>`: ''}${collectionBriefActions()}</div>
      <div class="collection-needs-metrics">
        <div class="collection-needs-metric"><span>Inventory gaps</span><strong>${fmt(inv.length)}</strong><small>${inv.length?'Graphemes or phonemes to collect':'No missing inventory examples'}</small></div>
        <div class="collection-needs-metric"><span>Targeted gaps</span><strong>${fmt(cases.length)} <em>/ ${fmt(total)}</em></strong><small>${cases.length?'Tracked goals needing examples':total?'All tracked goals met':'No targeted goals configured'}</small></div>
      </div>
      <div class="collection-needs-inventory"><div class="collection-inventory-heading"><strong>Inventory needs</strong><button type="button" class="mini-btn" data-copy-missing-phonemes="1" title="Copy missing phonemes, one per line" ${missingPhonemes?'':'disabled'}>Copy missing phonemes (${fmt(missingPhonemes)})</button></div>
        ${inv.length?`<div class="collection-gap-list" role="region" aria-label="Missing inventory examples" tabindex="0">${inventoryRows}</div>`:
          '<span class="collection-complete">✓ No inventory gaps</span>'}
      </div>
      <details class="requests-secondary" id="requestsSecondary" ${state.requestsSecondaryExpanded?'open':''}>
        <summary><span class="collection-goals-label">Tracked collection goals <b>${fmt(allCases.length)}</b></span>${goalHint}</summary>
        <div class="requests-secondary-scroll">${targetedRows||'<div class="small-print">No tracked collection goals. Use the optional spelling lookup below to add one.</div>'}
          <details class="request-details"><summary>Technical validation summary</summary><pre>${escape(report.summary||'')}</pre></details>
        </div>
      </details>
    </section>`;
  }
  function renderRequests() {
    // Example Requests is dedicated to GOLD collection and spelling lookup.
    const r=state.corpusAnalysis;
    const outdatedNotice=state.corpusAnalysisOutdated?'<div class="snapshot-outdated">Outdated example requests · Showing the last analysis. Choose Request Examples to refresh.</div>':'';
    const body=$('tabContent');
    body.classList.add('request-evidence-content');
    const previousPreview=body._quickGoldPreview;
    const previousScroll=body.querySelector('.quick-gold-list')?.scrollTop||0;
    $('tabToolbar').innerHTML=outdatedNotice+renderCollectionNeeds(r)+renderQuickCoverageForm()+renderQuickCoverageResult();
    body.innerHTML=renderQuickGoldWordsPanel();
    if(previousPreview===state.quickCoveragePreview){
      const list=body.querySelector('.quick-gold-list');if(list)list.scrollTop=previousScroll;
    }
    body._quickGoldPreview=state.quickCoveragePreview;
    bindRequestDetails();
  }
  // 066AY: Rule Evaluation fetches its evidence directly, without running
  // the separate Example Requests pipeline or requiring EM training.
  function invalidateRuleEvidence(){
    ++state.ruleEvidenceLoadToken;
    ++state.ruleEvidenceQueryToken;
    state.ruleEvidenceLoading=false;
    state.ruleEvidenceError='';
    state.ruleEvidenceOutdated=!!state.ruleEvidence;
    const supportBox=$('wordSupportEvidence');
    if(supportBox)supportBox.textContent='';
    state.ruleEvidenceSpelling=null;
    clearTimeout(state.ruleEvidenceSearchTimer);
    state.ruleEvidenceSearchTimer=null;
  }
  function requestRuleEvidencePage(delay=0){
    // Invalidate a pending page immediately, not only when the debounce
    // expires. A late response must never replace a newer search.
    clearTimeout(state.ruleEvidenceSearchTimer);
    const project=state.projectPath,token=++state.ruleEvidenceLoadToken;
    state.ruleEvidenceLoading=true;state.ruleEvidenceError='';
    renderRuleEvidenceList();
    const launch=()=>{
      state.ruleEvidenceSearchTimer=null;
      if(project===state.projectPath&&token===state.ruleEvidenceLoadToken)void loadRuleEvidence(true,true);
    };
    if(delay)state.ruleEvidenceSearchTimer=setTimeout(launch,delay);
    else launch();
  }
  async function loadRuleEvidence(force=false,pageOnly=false){
    if(!state.projectPath || (state.ruleEvidenceLoading && !force))return;
    if(!force && state.ruleEvidence && !state.ruleEvidenceOutdated && !state.ruleEvidenceError)return;
    clearTimeout(state.ruleEvidenceSearchTimer);state.ruleEvidenceSearchTimer=null;
    const project=state.projectPath,token=++state.ruleEvidenceLoadToken;
    const previous=state.ruleEvidence,wasOutdated=state.ruleEvidenceOutdated;
    state.ruleEvidenceLoading=true;
    state.ruleEvidenceError='';
    if(state.currentTab==='evaluation'){
      if(pageOnly)renderRuleEvidenceList();
      else renderRuleEvaluationEvidence();
    }
    try{
      const url='/api/rules/evidence?page='+encodeURIComponent(state.ruleEvidencePage||1)
        +'&status='+encodeURIComponent(state.ruleEvidenceFilter)+'&search='+encodeURIComponent(state.ruleEvidenceSearch)
        +(previous?.revision && previous.support_by_word?'&known_revision='+encodeURIComponent(previous.revision):'');
      const report=await api(url);
      if(token!==state.ruleEvidenceLoadToken || state.projectPath!==project)return;
      if(report.paging)state.ruleEvidencePage=report.paging.page;
      if(previous?.revision!==report.revision){++state.ruleEvidenceQueryToken;state.ruleEvidenceSpelling=null;}
      if(previous?.revision && report.revision===previous.revision && !report.support_by_word)
        report.support_by_word=previous.support_by_word;
      state.ruleEvidence=report;state.ruleEvidenceOutdated=false;
      if(state.currentTab==='words' && state.selectedWord)renderWordSupport();
    }catch(error){
      if(token!==state.ruleEvidenceLoadToken || state.projectPath!==project)return;
      state.ruleEvidenceError=error.status===404
        ? 'The Python server needs to be restarted to enable the Rulipop evidence view.'
        : readableError(error.message);
    }finally{
      if(token===state.ruleEvidenceLoadToken && state.projectPath===project){
        state.ruleEvidenceLoading=false;
        if(state.currentTab==='evaluation'){
          // Keep the search field focused and the glossary open while
          // changing pages/filters within the same immutable report.
          if(pageOnly && !wasOutdated && previous?.available && state.ruleEvidence?.available
              && previous.revision===state.ruleEvidence.revision
              && !$('evaluationEvidenceHeader')?.querySelector('.rule-evidence-message'))renderRuleEvidenceList();
          else renderRuleEvaluationEvidence();
        }
      }
    }
  }
  function renderRuleEvaluationEvidence(){
    const heading=$('evaluationEvidenceHeader'),list=$('ruleEvidenceList');
    if(!heading||!list)return;
    if(list.scrollTop>0)state.ruleEvidenceScrollTop=list.scrollTop;
    const report=state.ruleEvidence;
    const status=state.ruleEvidenceLoading?'<p class="rule-evidence-message" role="status">Loading Rulipop rule evidence…</p>':
      state.ruleEvidenceError?`<p class="rule-evidence-message warning" role="status">Rule evidence unavailable: ${escape(state.ruleEvidenceError)}</p>`:'';
    const search=$('ruleEvidenceSearch'),focused=!!search&&document.activeElement===search;
    const filterFocused=!!$('ruleEvidenceFilter')&&document.activeElement===$('ruleEvidenceFilter');
    const selection=focused?[search.selectionStart,search.selectionEnd]:null;
    const glossaryOpen=heading.querySelector('.rule-evidence-explainer')?.open;
    heading.innerHTML=(state.ruleEvidenceOutdated?'<div class="snapshot-outdated">Rule evidence may be outdated. Run Evaluate Rules for current application counts.</div>':'')+status+ruleEvidencePanel(report);
    const filter=$('ruleEvidenceFilter');if(filter)filter.value=state.ruleEvidenceFilter;
    const glossary=heading.querySelector('.rule-evidence-explainer');if(glossary)glossary.open=!!glossaryOpen;
    const nextSearch=$('ruleEvidenceSearch');
    if(focused&&nextSearch){nextSearch.focus({preventScroll:true});if(selection)nextSearch.setSelectionRange(...selection);}
    else if(filterFocused&&filter)filter.focus({preventScroll:true});
    renderRuleEvidenceList();
    if(!report?.available)list.innerHTML='';
  }
  function bindRequestDetails(){
    const secondary=$('requestsSecondary');
    if(secondary)secondary.addEventListener('toggle',()=>{state.requestsSecondaryExpanded=secondary.open;});
  }
  async function previewRuleSpelling(input,line){
    // The same button is a true toggle, including while a request is pending.
    const previous=state.ruleEvidenceSpelling;
    if(previous && previous.input===input && previous.line===line){
      ++state.ruleEvidenceQueryToken; // Discard any pending response after collapse.
      state.ruleEvidenceSpelling=null;
      renderRuleEvidenceList();
      return;
    }
    if(state.busy||state.quickCoverageBusy)return;
    if(!(await ensureSaved()))return;
    // Unlike the old button, this renders an explanation NEXT TO THE RULE.
    // The main quick-coverage form stays exactly as the user left it.
    const project=state.projectPath,token=++state.ruleEvidenceQueryToken;
    state.ruleEvidenceSpelling={input,line,loading:true};
    renderRuleEvidenceList();
    try{
      const result=await api('/api/coverage/preview',{method:'POST',body:JSON.stringify({graphemes:input,position:'ANYWHERE',min_words:3})});
      if(token!==state.ruleEvidenceQueryToken || state.projectPath!==project)return;
      state.ruleEvidenceSpelling={input,line,result};
      renderRuleEvidenceList();
    }catch(err){
      if(token!==state.ruleEvidenceQueryToken || state.projectPath!==project)return;
      state.ruleEvidenceSpelling={input,line,error:'Could not check spelling-only GOLD: '+readableError(err.message)};
      renderRuleEvidenceList();
    }
  }
  // 066N: a shared progress readout in the application header, independent
  // of the selected results tab. This uses the SAME evaluation snapshot as
  // Corpus Words and Rule Evaluation; it never starts another calculation.
  function updateGlobalRuleProgress() {
    const node=$('globalRuleProgress');
    if(!node)return;
    const result=state.result;
    const metrics=result?.valid ? result.metrics : null;
    const numeric=(value)=>(value===null||value===undefined||value==='') ? null : Number.isFinite(Number(value)) ? Math.max(0,Math.min(100,Number(value))) : null;
    const accuracy=metrics ? numeric(metrics.accuracy) : null;
    const coverage=metrics ? numeric(metrics.coverage) : null;
    const available=accuracy!==null && coverage!==null;
    const status=state.evaluatingRules ? 'evaluating'
      :state.evaluationFailed ? 'error'
      :result && !result.valid ? 'invalid'
      :state.resultOutdated && available ? 'outdated'
      :available ? 'current' : 'empty';
    const label={evaluating:'Evaluating…',error:'Evaluation failed',invalid:'Validation failed',outdated:'Outdated',current:'Current evaluation',empty:'Not evaluated'}[status];
    const acc=$('globalRuleAccuracy'), cov=$('globalRuleCoverage');
    acc.textContent=available ? fmt(accuracy)+'%' : '—';
    cov.textContent=available ? fmt(coverage)+'%' : '—';
    // 066W: raw counts stay in fixed slots (also when the snapshot is outdated).
    $('globalRuleAccuracyCount').textContent=available ? `${fmt(metrics.correct)} / ${fmt(metrics.gold)} GOLD correct` : '— / — GOLD correct';
    $('globalRuleCoverageCount').textContent=available ? `${fmt(metrics.complete)} / ${fmt(metrics.total)} complete` : '— / — complete';
    node.dataset.status=status;
    const badge=$('globalRuleStatus');
    badge.textContent=label;
    badge.hidden=status==='current';
    const bar=$('globalRuleTrack');
    $('globalRuleFill').style.width=(available?accuracy:0)+'%';
    if(available)bar.setAttribute('aria-valuenow',accuracy.toFixed(2));
    else bar.removeAttribute('aria-valuenow');
    bar.setAttribute('aria-valuetext',available ? `${fmt(accuracy)}% exact-match accuracy; ${fmt(coverage)}% coverage. ${label}.` : label);
    const counts=available ? `${metrics.correct}/${metrics.gold} GOLD correct · ${metrics.complete}/${metrics.total} complete pronunciations` : '';
    node.title=`${label}${counts ? ' · '+counts : ''}`;
  }
  function evaluationDuration(result, outdated, running, failed) {
    const seconds=result?.elapsed_seconds;
    if(!result?.valid||outdated||running||failed||typeof seconds!=='number'||!Number.isFinite(seconds)||seconds<0)return '';
    return assistantDuration(seconds);
  }
  function updateStats() {
    updateGlobalRuleProgress();
    const r=state.result, m=r?.metrics;
    $('runStatus').textContent=r ? (state.resultOutdated?'Outdated':r.valid?'✓ Evaluated':'✕ Validation failed'):'Not evaluated';
    $('runStatus').className='status-indicator'+(r?(state.resultOutdated?' outdated':r.valid?' pass':' bad'):'');
    const elapsed=$('evaluationElapsed');
    if(elapsed){
      elapsed.textContent=evaluationDuration(r,state.resultOutdated,state.evaluatingRules||state.busy,state.evaluationFailed);
      elapsed.hidden=!elapsed.textContent;
    }
    $('statAccuracy').textContent=m?.accuracy===null||!m?'—':fmt(m.accuracy)+'%';
    $('statCoverage').textContent=m?fmt(m.coverage)+'%':'—';
    $('statUncovered').textContent=m?fmt(m.uncovered):'—';
    $('statIncorrect').textContent=m?fmt(m.incorrect):'—';
    // 066CC-E: use the evaluation snapshot, never trigger a separate run.
    const perCounts=Number.isSafeInteger(m?.per_edit_count)&&m.per_edit_count>=0&&Number.isSafeInteger(m?.per_reference_phonemes)&&m.per_reference_phonemes>0;
    $('statPER').textContent=formatPER(m?.per_edit_count,m?.per_reference_phonemes,m?.per_on_completed);
    $('statPERSub').textContent=perCounts ? `${fmt(m.per_edit_count)} edits / ${fmt(m.per_reference_phonemes)} GOLD phonemes` : 'Complete GOLD only';
    $('statPERCard').title='Phoneme edit distance / reference phonemes. Complete GOLD pronunciations only; UNCOVERED, CONFLICT and words without GOLD are excluded.'+(Number.isInteger(m?.per_completed_gold)?` ${fmt(m.per_completed_gold)} complete GOLD words.`:'');
    $('statConflict').textContent=m?fmt(m.conflicts):'—';
    $('statAccuracySub').textContent=m?`${m.correct} / ${m.gold} GOLD correct`:'Against GOLD';
    $('statCoverageSub').textContent=m?`${m.complete}/${m.total} complete · Partial prefix: ${fmt(m.partial_reach)}%`:'Complete pronunciations';
    $('statCoverageSub').title=m ? `${m.complete}/${m.total} complete · ${m.partial_note||'Partial reach is not GOLD accuracy.'}` : 'Partial reach shows how far existing rules can advance in a word; it is not accuracy.';
    $('statPartialReach').textContent=m?fmt(m.partial_reach)+'%':'—';
    $('partialReachFill').style.width=m?Math.max(0,Math.min(100,Number(m.partial_reach)||0))+'%':'0%';
    $('localMatchSummary').textContent=m?`Potential local matches anywhere: ${fmt(m.local_match_coverage)}% (not accuracy)`:'Potential local matches anywhere: —';
  }
  function refreshActiveTabInPlace() {
    const body=$('tabContent'), revisions=$('revisionHistory');
    const previousScroll=body.scrollTop, revisionsScroll=revisions?.scrollTop||0;
    renderCurrentTab();
    body.scrollTop=previousScroll;
    if(revisions)revisions.scrollTop=revisionsScroll;
  }
  // Track which operation auto-opened Diagnostics, without treating a drawer
  // explicitly opened through View -> Diagnostics as dismissible on success.
  function openDiagnostics() {
    const drawer=$('diagnosticsDrawer');
    state.autoDiagnosticsSource=null;
    renderDiagnostics();
    drawer.hidden=false;
    $('closeDiagnosticsButton').focus();
  }
  function openDiagnosticsFor(source) {
    openDiagnostics();
    state.autoDiagnosticsSource=source;
  }
  function closeDiagnostics() {
    $('diagnosticsDrawer').hidden=true;
    state.autoDiagnosticsSource=null;
  }
  function closeResolvedDiagnostics(source) {
    if(state.autoDiagnosticsSource===source && !$('diagnosticsDrawer').hidden)closeDiagnostics();
  }
  function switchTab(tab) {
    if(tab==='diagnostics'){openDiagnostics();return;}
    if(tab==='progress')tab='evaluation'; // Previous project UI snapshots remain readable.
    closeDiagnostics();
    if(state.currentTab==='evaluation' && $('ruleEvidenceList'))state.ruleEvidenceScrollTop=$('ruleEvidenceList').scrollTop;
    state.currentTab=tab;
    const chosen=document.querySelector(`.tab[data-tab="${tab}"]`);
    if(chosen){chosen.classList.remove('updated');chosen.removeAttribute('title');}
    rememberWorkspaceUI();
    document.querySelectorAll('.tab').forEach(b=>{
      const active=b.dataset.tab===tab;
      b.classList.toggle('active',active);
      b.setAttribute('aria-selected',String(active));
    });
    $('evaluationPanel').hidden=tab!=='evaluation';
    $('emControls').hidden=tab!=='mappings';
    $('tabContent').hidden=tab==='evaluation';
    $('tabContent').classList.toggle('request-evidence-content',tab==='requests');
    $('tabToolbar').hidden=!['words','requests','mappings'].includes(tab);
    $('tabToolbar').dataset.activeTab=tab;
    if(tab!=='mappings')$('tabToolbar').innerHTML='';
    $('tabContent').scrollTop=0;
    $('evaluationPanel').scrollTop=0;
    renderCurrentTab();
    if(tab==='mappings'){updateEMRetrainHint();loadMappings();if(typeof loadEMAssistantInvitation==='function')loadEMAssistantInvitation();}
    if(tab==='evaluation' && (!state.ruleEvidence || state.ruleEvidenceOutdated || state.ruleEvidenceError))loadRuleEvidence();
  }
  function renderCurrentTab() {
    ({words:renderWords,requests:renderRequests,mappings:renderMappings,evaluation:renderProgress})[state.currentTab]?.();
  }
  function orderedWords() {
    let rows=(state.result?.rows||[]).slice();
    const term=state.wordSearch.trim().toLocaleLowerCase();
    if(term) rows=rows.filter(r=>r.word.toLocaleLowerCase().includes(term) || (r.reference||[]).join(' ').toLocaleLowerCase().includes(term));
    if(state.wordFilter==='attention') rows=rows.filter(r=>!['OK','NO_GOLD'].includes(r.assessment));
    else if(state.wordFilter!=='all') rows=rows.filter(r=>r.assessment===state.wordFilter);
    const priority={UNCOVERED:0,CONFLICT:0,INCORRECT:1,WARNING:2,NO_GOLD:3,OK:4};
    if(state.wordSort==='status') rows.sort((a,b)=>(priority[a.assessment]??10)-(priority[b.assessment]??10) || a.corpus_order-b.corpus_order);
    else if(state.wordSort==='alpha') rows.sort((a,b)=>a.word.localeCompare(b.word));
    return rows;
  }
  function wordPlayground() {
    return `<div class="detail-card"><div class="overline">Quick G2P · Rule-only mode</div><div class="toolbar-inline" style="margin-top:8px;margin-bottom:0"><span class="quick-g2p-field"><input id="tryWord" class="field quick-g2p-input" placeholder="Type any word…" aria-label="Word to transcribe" autocomplete="off"><button id="tryWordClear" class="quick-g2p-clear" type="button" aria-label="Clear Quick G2P word" title="Clear word" hidden>×</button></span><button id="tryWordButton" class="mini-btn">Transcribe</button></div><div id="tryWordResult" role="status" aria-live="polite"></div></div>`;
  }
  function bindWordPlayground() {
    const input=$('tryWord'), button=$('tryWordButton'), output=$('tryWordResult'), clear=$('tryWordClear');
    if(!input||!button||!output||!clear)return;
    // 066BF: A transcription only belongs to the word that produced it.
    // Editing (including clearing) the input removes its old transcription.
    // Invalidate pending requests so they cannot resurrect stale output.
    let requestVersion=0;
    const syncClearButton=()=>{clear.hidden=!input.value;};
    input.addEventListener('input',()=>{requestVersion++;output.replaceChildren();});
    input.addEventListener('input',syncClearButton);
    // 066BG: Explicit, always-visible (when nonempty) keyboard-accessible ×.
    // Dispatch the same input event as manual deletion: clear the result and
    // invalidate a transcription that might still be running.
    clear.addEventListener('click',()=>{
      input.value='';input.dispatchEvent(new Event('input',{bubbles:true}));input.focus();
    });
    syncClearButton();
    const submit=async()=>{
      const word=input.value.trim(), version=++requestVersion;
      const current=()=>version===requestVersion && input.isConnected &&
        $('tryWord')===input && $('tryWordResult')===output && input.value.trim()===word;
      if(!word){output.replaceChildren();return;}
      if(!(await ensureSaved())||!current())return;
      try{
        const response=await api('/api/transcribe',{method:'POST',body:JSON.stringify({word})});
        if(!current())return;
        if(!response.valid){output.innerHTML=`<div class="impact danger-text">${escape(response.diagnostics?.[0]?.message||'Invalid rules')}</div>`;return;}
        const r=response.result;
        output.innerHTML=`<div class="code-line"><b>${escape(r.word)}</b> → ${escape(r.phonemes.join(' ')||'—')} <span class="status-pill ${escape(r.status)}">${escape(r.status)}</span></div>`;
      }catch(err){
        if(!current())return;
        const message=document.createElement('div');
        message.className='impact danger-text';
        message.textContent=err.message;
        output.replaceChildren(message);
      }
    };
    button.addEventListener('click',submit);
    input.addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();submit();}});
  }
  // 066P: Rule progress belongs in the global header, not Corpus Words.
  function renderWords() {
    const v=state.corpusValidation;
    const validationNotice=compactCorpusValidation();
    const corpusErrors=v&&!v.valid?(v.diagnostics||[]).filter(d=>d.severity==='ERROR'):[];
    const errorList=corpusErrors.length?`<div class="corpus-errors-list"><h3>Corpus errors · ${corpusErrors.length}</h3><p class="helptext">Fix each entry and run Validate Corpus again. Double-click an error to open its source line.</p>${corpusErrors.map((d,i)=>`<div class="diag-item ERROR inline-corpus-error" data-corpus-diagnostic="${i}" tabindex="0" role="button"><b>${escape(String(d.file||'GOLD corpus').split(/[\\/]/).pop())} · Line ${escape(d.line??'—')}</b><div>${escape(d.message)}</div>${d.advice?`<div class="muted">${escape(d.advice)}</div>`:''}</div>`).join('')}</div>`:'';
    const bindCorpusErrors=()=>{document.querySelectorAll('[data-corpus-diagnostic]').forEach(el=>{const diagnostic=corpusErrors[Number(el.dataset.corpusDiagnostic)];el.addEventListener('dblclick',()=>openDiagnostic(diagnostic));el.addEventListener('keydown',event=>{if(event.key==='Enter'||event.key===' '){event.preventDefault();openDiagnostic(diagnostic);}});});};
    const wordControls=`<div class="toolbar-inline words-filters"><input id="wordSearch" type="search" class="field" placeholder="Find a word…" aria-label="Find a word" value="${escape(state.wordSearch)}"><select id="wordFilter" class="field" aria-label="Filter word status"><option value="all">All statuses</option><option value="attention">Attention only</option><option value="UNCOVERED">UNCOVERED</option><option value="INCORRECT">INCORRECT</option><option value="WARNING">WARNING</option><option value="OK">CORRECT</option><option value="NO_GOLD">No GOLD</option></select><select id="wordSort" class="field" aria-label="Sort corpus words"><option value="status">Problems first</option><option value="corpus">Corpus order</option><option value="alpha">A–Z</option></select></div><div class="right-tools words-table-heading"><h3>All input words</h3><span id="wordCount" class="count-label"></span></div>`;
    const outdatedNotice=(state.resultOutdated||corpusErrors.length)?'<div class="snapshot-outdated">Previous evaluation retained. Correct corpus errors and run Validate Corpus / Evaluate Rules before using its results to add exceptions.</div>':'';
    $('tabToolbar').innerHTML=validationNotice+outdatedNotice+wordPlayground()+(state.result?.valid?wordControls+'<div class="word-exception-toolbar"><span id="exceptionSelectionCount">0 GOLD words selected</span><button id="exceptionSelectFiltered" class="mini-btn" type="button">Select filtered GOLD</button><button id="exceptionClearSelection" class="mini-btn" type="button">Clear selection</button><button id="exceptionBatchButton" class="mini-btn primary-mini" type="button" disabled>Add selected to lexical exceptions</button></div>':'');
    if(!state.result?.valid) {
      $('tabContent').innerHTML=errorList||'<div class="empty">Click <b>Evaluate Rules</b> to evaluate the current rules against a corpus. Single-word transcription remains available above.</div>';
      bindWordPlayground();bindCorpusErrors();return;
    }
    // Word details and the table live in the independently scrolling body.
    $('tabContent').innerHTML=errorList+'<table class="data-table word-table"><thead><tr><th><span class="sr-only">Select GOLD</span></th><th class="result-index-heading" scope="col" title="Position in filtered results">#</th><th>Word</th><th>Status</th><th>Prediction</th></tr></thead><tbody id="wordRows"></tbody></table>';
    bindWordPlayground();bindCorpusErrors();
    $('wordFilter').value=state.wordFilter; $('wordSort').value=state.wordSort;
    const refresh=()=>{state.wordVisibleLimit=650;$('tabContent').scrollTop=0;updateWordTable();};
    $('wordSearch').addEventListener('input',e=>{state.wordSearch=e.target.value;refresh();});
    $('wordFilter').addEventListener('change',e=>{state.wordFilter=e.target.value;refresh();});
    $('wordSort').addEventListener('change',e=>{state.wordSort=e.target.value;refresh();});
    $('exceptionSelectFiltered').addEventListener('click',()=>{
      if(state.resultOutdated || (state.corpusValidation && !state.corpusValidation.valid)){toast('Resolve corpus validation errors and reevaluate before selecting GOLD exceptions.',true);return;}
      const eligible=orderedWords().filter(wordCanBeException).slice(0,200);
      for(const row of eligible){if(state.selectedExceptionWords.size>=200)break;state.selectedExceptionWords.add(row.word);}
      updateWordTable();toast(`Selected ${eligible.length} eligible GOLD word(s).`);
    });
    $('exceptionClearSelection').addEventListener('click',()=>{state.selectedExceptionWords.clear();updateWordTable();});
    $('exceptionBatchButton').addEventListener('click',openBatchExceptionDialog);
    updateWordTable();
  }
  function wordCanBeException(r) {
    return !!(r?.reference?.length && r.source!=='lexicon');
  }
  function updateExceptionSelectionToolbar() {
    const count=state.selectedExceptionWords.size;
    const label=$('exceptionSelectionCount'), add=$('exceptionBatchButton');
    if(label)label.textContent=`${count} GOLD word(s) selected`;
    if(add){add.disabled=!count||state.resultOutdated||(state.corpusValidation&&!state.corpusValidation.valid)||state.busy;add.textContent=`Add ${count} to lexical exceptions`;}
  }
  // 066Q: The active GOLD word owns an inline detail row. The word trigger
  // stays in place when details open/close; never scroll to the top or move
  // keyboard focus to Close Details after a pointer click.
  function updateWordTable() {
    const rows=orderedWords();
    $('wordCount').textContent=`${rows.length} of ${state.result?.rows?.length||0}`;
    const visible=rows.slice(0,state.wordVisibleLimit||650);
    // A stale expansion should not reappear when a word becomes visible later
    // under a different search, status filter or sort order.
    if(state.selectedWord && !visible.some(r=>r.word===state.selectedWord))state.selectedWord=null;
    const host=$('wordRows');
    host.innerHTML=visible.map((r,i)=>`<tr data-word="${escape(r.word)}" class="${r.word===state.selectedWord?'selected':''}"><td>${wordCanBeException(r)?`<input type="checkbox" data-gold-word="${escape(r.word)}" aria-label="Select ${escape(r.word)} as lexical exception" ${state.selectedExceptionWords.has(r.word)?'checked':''} ${(state.resultOutdated||(state.corpusValidation&&!state.corpusValidation.valid))?'disabled':''}>`:''}</td><td class="result-index" title="Word #${i+1} in the current filtered results">#${i+1}</td><td class="word-name"><button class="word-toggle" data-toggle-word="${escape(r.word)}" type="button" aria-controls="word-inline-detail" aria-expanded="${r.word===state.selectedWord?'true':'false'}" aria-label="${r.word===state.selectedWord?'Hide':'Show'} details for ${escape(r.word)}">${escape(r.word)}</button></td><td><span class="status-pill ${escape(r.assessment)}">${escape(r.assessment==='OK'?'CORRECT':r.assessment)}</span></td><td class="muted">${escape((r.phonemes||[]).join(' ')||'—')}</td></tr>`).join('');
    if(!rows.length)host.innerHTML='<tr><td colspan="5" style="text-align:center;color:#899bb0;padding:17px">No matching words.</td></tr>';
    if(visible.length<rows.length){
      const next=Math.min(650,rows.length-visible.length);
      host.insertAdjacentHTML('beforeend',`<tr class="word-more-row"><td colspan="5"><span class="muted">Showing ${visible.length} of ${rows.length} matching words</span> <button id="wordShowMore" type="button" class="mini-btn">Show ${next} more</button></td></tr>`);
      $('wordShowMore').addEventListener('click',()=>{
        state.wordVisibleLimit=visible.length+next;
        updateWordTable();
        // Move keyboard focus to the first newly displayed word, without jumping.
        host.querySelectorAll('[data-toggle-word]')[visible.length]?.focus({preventScroll:true});
      });
    }
    host.querySelectorAll('tr[data-word]').forEach(tr=>tr.addEventListener('click',e=>{
      // Checkbox selection is independent from opening word details.
      if(e.target.closest('[data-gold-word]'))return;
      state.selectedWord=state.selectedWord===tr.dataset.word?null:tr.dataset.word;
      renderWordDetail();
    }));
    host.querySelectorAll('[data-gold-word]').forEach(input=>input.addEventListener('change',()=>{
      if(input.checked){
        if(state.selectedExceptionWords.size>=200){input.checked=false;toast('Select up to 200 GOLD words per batch.',true);return;}
        state.selectedExceptionWords.add(input.dataset.goldWord);
      } else state.selectedExceptionWords.delete(input.dataset.goldWord);
      updateExceptionSelectionToolbar();
    }));
    renderWordDetail();
    updateExceptionSelectionToolbar();
  }
  function renderWordSupport(){
    const box=$('wordSupportEvidence'),report=state.ruleEvidence;
    if(!box)return;
    box.textContent='';
    if(state.ruleEvidenceOutdated||state.ruleEvidenceError||!report?.observed_available)return;
    const events=report.support_by_word?.[state.selectedWord];
    if(!Array.isArray(events))return;
    for(const e of events){
      const line=document.createElement('div');
      line.className='line rule-support';
      line.textContent=`Position ${e.position} · Supporting rule line ${e.line} prevents a conflict between selected line ${e.selected} and line(s) ${e.rivals.join(', ')}.`;
      box.append(line);
    }
  }
  function renderWordDetail() {
    const host=$('wordRows'); if(!host)return;
    // In-place DOM changes preserve the vertical position of the word clicked.
    // Do not replace the entire table or scroll the results pane.
    host.querySelector('tr.word-inline-detail')?.remove();
    host.querySelectorAll('tr[data-word]').forEach(tr=>{
      const expanded=tr.dataset.word===state.selectedWord;
      tr.classList.toggle('selected',expanded);
      const button=tr.querySelector('[data-toggle-word]');
      if(button){
        button.setAttribute('aria-expanded',String(expanded));
        button.setAttribute('aria-label',`${expanded?'Hide':'Show'} details for ${tr.dataset.word}`);
      }
    });
    if(!state.selectedWord)return;
    const row=Array.from(host.querySelectorAll('tr[data-word]')).find(tr=>tr.dataset.word===state.selectedWord);
    if(!row)return;
    const r=state.result?.rows?.find(x=>x.word===state.selectedWord);
    if(!r)return;
    const traces=(r.trace||[]).map(t=>`<div class="line">Position ${t.position+1}: <b>${escape(t.input)}</b> → ${escape((t.output||[]).join(' ')||state.emptySymbol)} <span class="muted">(rule line ${t.line})</span></div>`).join('');
    const diagnoses=(r.diagnostics||[]).map(d=>`<div class="line"><strong>${escape(d.code)}</strong>: ${escape(d.message)}</div>`).join('');
    const exception=(r.reference&&r.source!=='lexicon')?`<button id="addException" class="mini-btn" type="button">＋ Add GOLD to lexical exceptions</button>`:'';
    const reach=(r.status==='UNCOVERED' && r.orthographic_chars)?`<div class="summary-note">Rule-reachable prefix: ${r.reachable_prefix_chars}/${r.orthographic_chars} orthographic characters (not a pronunciation).</div>`:'';
    const gold=(r.reference||[]).join(' ');
    const generated=(r.phonemes||[]).join(' ');
    const goldContent=gold?escape(gold):'<span class="pronunciation-unavailable">No GOLD transcription</span>';
    const generatedContent=generated?escape(generated):'<span class="pronunciation-unavailable">No complete pronunciation</span>';
    row.insertAdjacentHTML('afterend',`<tr class="word-inline-detail"><td colspan="5"><section id="word-inline-detail" class="detail-card" role="region" aria-label="Details for ${escape(r.word)}"><div class="right-tools"><h3>${escape(r.word)}</h3><span class="status-pill ${escape(r.assessment)}">${escape(r.assessment==='OK'?'CORRECT':r.assessment)}</span></div><div class="word-pronunciations" aria-label="Reference and generated pronunciations"><div class="word-pronunciation gold"><span class="word-pronunciation-label">GOLD pronunciation <span>(reference)</span></span><div class="word-pronunciation-phones">${goldContent}</div></div><div class="word-pronunciation generated"><span class="word-pronunciation-label">Generated pronunciation <span>(Rulipop)</span></span><div class="word-pronunciation-phones">${generatedContent}</div></div></div><div class="summary-note">Source: ${escape(r.source)} · Corpus line: ${r.input_line}</div>${reach}<div class="detail-list">${traces||''}<div id="wordSupportEvidence"></div>${diagnoses||''}</div><div class="details-actions"><button id="closeWord" class="mini-btn" type="button">Close details</button>${exception}</div></section></td></tr>`);
    renderWordSupport();
    if(r.trace?.length && state.currentTab==='words' && !state.ruleEvidenceLoading &&
       (!state.ruleEvidence || state.ruleEvidenceOutdated))void loadRuleEvidence();
    $('closeWord').addEventListener('click',()=>{
      const trigger=row.querySelector('[data-toggle-word]');
      state.selectedWord=null;
      renderWordDetail();
      // Explicit Close Details returns keyboard focus to the same word.
      trigger?.focus({preventScroll:true});
    });
    if($('addException'))$('addException').addEventListener('click',()=>openExceptionDialog(r.word));
  }
  let mappingDebounce;
  // 066I: selection and display always share the exact same server-side
  // criteria. Blank thresholds disable that criterion without rounding it.
  function mappingFilters(limit=state.mappingPageSize||50,offset=state.mappingOffset||0) {
    // 066AD: with no search, Either side and All are mathematically identical.
    // Use the legacy API's `all` value so a hard-refreshed browser still loads
    // trained mappings if the local Python server has not been restarted yet.
    const scope=state.mappingScope==='either' && !String(state.mappingSearch||'').trim()
      ? 'all' : state.mappingScope;
    const params=new URLSearchParams({search:state.mappingSearch,scope,operation:state.mappingOperation,limit:String(limit),offset:String(offset)});
    params.set('sort_mode',state.mappingSortMode||'expected');
    params.set('prob_op',state.mappingProbOperator||'gte');
    const prob=String(state.mappingProbThreshold??'').trim();
    const count=String(state.mappingMinExpected??'').trim();
    if(prob)params.set('prob_value',prob);
    if(count)params.set('expected_min',count);
    params.set('exclude_existing',String(state.mappingExcludeExisting===true));
    return params;
  }
  // 066AC: one consistent, auto-applied filter workflow. Draft state exists
  // only while the user is typing; dropdowns and checkboxes apply immediately.
  // Preserve partial/invalid numeric input without sending it to the server.
  const mappingFilterKeys=['mappingSearch','mappingScope','mappingOperation',
    'mappingProbOperator','mappingProbThreshold','mappingMinExpected',
    'mappingSortMode','mappingExcludeExisting'];
  function mappingFilterSnapshot() {
    return Object.fromEntries(mappingFilterKeys.map(k=>[k,state[k]]));
  }
  function mappingDraft() {return state.mappingDraftFilters||mappingFilterSnapshot();}
  function mappingFiltersPending() {
    const draft=state.mappingDraftFilters;
    return !!draft && mappingFilterKeys.some(k=>draft[k]!==state[k]);
  }
  function mappingValidThresholds(criteria=state) {
    const prob=String(criteria.mappingProbThreshold??'').trim();
    const count=String(criteria.mappingMinExpected??'').trim();
    const validNumber=v=>/^\d+(?:\.\d+)?$/.test(v) && Number.isFinite(Number(v));
    if(prob && (!validNumber(prob)||Number(prob)>100))return 'Probability must be between 0 and 100 (decimal point allowed).';
    if(count && !validNumber(count))return 'Minimum expected count must be nonnegative (decimal point allowed).';
    return '';
  }
  function mappingShowPending(error='') {
    error=error||mappingValidThresholds(mappingDraft());
    const pending=mappingFiltersPending();
    const note=$('mappingFilterPending');
    if(note){
      note.hidden=!pending;
      note.textContent=error?'Check numeric filter':'Updating results…';
    }
    const help=$('mappingFilterHelp');
    if(help){
      help.textContent=error||'Filters apply automatically · Empty numeric fields mean All';
      help.classList?.toggle?.('mapping-filter-error',!!error);
    }
  }
  function mappingUpdateDraft(key,value) {
    if(!state.mappingDraftFilters)state.mappingDraftFilters=mappingFilterSnapshot();
    state.mappingDraftFilters[key]=value;
    // Prevent an old request from replacing the live input during debounce.
    ++mappingRequestToken;
    clearTimeout(mappingDebounce);
    const error=mappingValidThresholds(mappingDraft());
    mappingShowPending(error);
    if(!error)mappingDebounce=setTimeout(()=>applyMappingFilters(true),380);
  }
  // Each select/checkbox applies immediately. If text was already entered,
  // apply it together with the select, unless a numeric draft is invalid.
  function mappingApplyQuickFilter(key,value) {
    if(!state.mappingDraftFilters)state.mappingDraftFilters=mappingFilterSnapshot();
    state.mappingDraftFilters[key]=value;
    clearTimeout(mappingDebounce);
    const error=mappingValidThresholds(mappingDraft());
    if(!error){applyMappingFilters(true);return;}
    state[key]=value;
    state.mappingOffset=0;
    state.selectedMappings.clear();
    const content=$('tabContent');if(content)content.scrollTop=0;
    mappingShowPending(error);
    loadMappings();
  }
  function applyMappingFilters(silent=false) {
    // A timer can fire after a re-render, so the draft is authoritative.
    // Live inputs may still be focused; their input handlers update the draft.
    const draft={...mappingDraft()};
    draft.mappingProbThreshold=String(draft.mappingProbThreshold??'').trim();
    draft.mappingMinExpected=String(draft.mappingMinExpected??'').trim();
    const error=mappingValidThresholds(draft);
    if(error){mappingShowPending(error);if(!silent)toast(error,true);return;}
    clearTimeout(mappingDebounce);
    if(!mappingFiltersPending()){
      state.mappingDraftFilters=null;
      mappingShowPending();
      // A pending keystroke may have invalidated an in-flight response even
      // when the user finally restored the original search string.
      loadMappings();return;
    }
    Object.assign(state,draft);
    state.mappingDraftFilters=null;
    state.mappingOffset=0;
    state.selectedMappings.clear();
    const content=$('tabContent');if(content)content.scrollTop=0;
    mappingShowPending();
    loadMappings();
  }
  function resetMappingFilters() {
    Object.assign(state,{
      mappingSearch:'',mappingScope:'either',mappingOperation:'',
      mappingProbOperator:'gte',mappingProbThreshold:'',mappingMinExpected:'',
      mappingExcludeExisting:false,mappingSortMode:'expected',mappingOffset:0,
    });
    state.mappingDraftFilters=null;
    state.selectedMappings.clear();
    clearTimeout(mappingDebounce);
    const content=$('tabContent');if(content)content.scrollTop=0;
    loadMappings();
  }
  function mappingExpectedLabel(expected) {
    if(!Number.isFinite(Number(expected)))return '—';
    if(Number(expected)>0 && Number(expected)<0.001)return '<0.001';
    return Number(expected).toLocaleString('en-US',{minimumFractionDigits:3,maximumFractionDigits:3});
  }
  // A contextual rule does not imply that a mapping is already fully covered.
  let mappingRequestToken=0;
  async function loadMappings() {
    const token=++mappingRequestToken;
    try {
      // 066H: use the SAVED EM.cfg operation list, independently from the
      // mapping table's current page. This also works with older servers that
      // do not yet advertise operation metadata in /api/mappings.
      let configuredOperations=[];
      try {
        const config=await api('/api/config/em_cfg');
        if(token!==mappingRequestToken)return;
        const field=(config.fields||[]).find(f=>f.name==='ALLOWED_OPERATIONS');
        if(Array.isArray(field?.value)){
          configuredOperations=field.value.filter(o=>o &&
              Number.isInteger(o.graphemes) && o.graphemes>0 &&
              Number.isInteger(o.phonemes) && o.phonemes>=0)
            .map(o=>`${o.graphemes}->${o.phonemes}`);
        }
      }catch(error){
        // Legacy backend compatibility below. A configuration lookup error
        // must not prevent viewing existing EM mappings.
      }
      if(token!==mappingRequestToken)return;
      const params=mappingFilters(); // includes scope:state.mappingScope,operation:state.mappingOperation and offset:String(state.mappingOffset||0)
      const res=await api('/api/mappings?'+params.toString());
      if(token!==mappingRequestToken)return; // Ignore results from an older filter request.
      // If a refreshed filter/model now has fewer pages, go to its final page.
      if(res.available && res.total>0 && state.mappingOffset>=res.total){
        state.mappingOffset=Math.floor((res.total-1)/state.mappingPageSize)*state.mappingPageSize;
        await loadMappings();return;
      }
      if(token!==mappingRequestToken)return;
      state.mappingLoadError=null;
      state.mappings=res.rows;state.mappingCount=res.total;state.mappingAvailable=res.available;state.emStale=!!res.stale;state.mappingMessage=res.message;
      const advertisedOperations=Array.isArray(res.operations)
        ? res.operations.filter(op=>/^\d+->\d+$/.test(op)) : [];
      // The authoritative saved configuration is validated against the model
      // by /api/mappings whenever res.available is true. Never infer the full
      // operation set from a page that starts with 180 x 1→1 rows (066G bug).
      // Only if BOTH complete sources are missing, show the original six
      // legacy options plus any other types in the visible rows.
      const legacy=['1->1','1->2','2->1','1->0','2->2','3->2'];
      const fallback=[...legacy,...(res.rows||[]).map(m=>m.operation)];
      // 066AM: when the snapshot is stale, its operation list must come from
      // training metadata, not from a possibly edited current EM.cfg.
      const operations=state.emStale
        ? (advertisedOperations.length ? advertisedOperations : (res.rows||[]).map(m=>m.operation))
        : (configuredOperations.length ? configuredOperations :
            (advertisedOperations.length ? advertisedOperations : fallback));
      state.mappingOperations=res.available ? [...new Set(operations)] : [];
      if(!res.available)state.selectedMappings.clear();
      updateEMRetrainHint();
      if(state.currentTab==='mappings')renderMappings();
    }catch(err){
      if(token!==mappingRequestToken)return;
      const oldServer=err.status===422 && state.mappingScope==='either';
      const message=oldServer
        ? 'The local Python server is still running an older version. Stop SweetG2P with Ctrl+C, start it again, and reload the browser. Your EM model is not deleted.'
        : 'Cannot load EM mappings: '+err.message;
      state.mappingLoadError=message;
      // An API error is not proof that no trained model exists. Clear the
      // displayed page so it cannot be mistaken for the current filter result.
      state.mappingAvailable=false;
      state.mappingMessage=message;
      state.mappings=[];
      state.mappingCount=0;
      state.mappingOperations=[];
      state.selectedMappings.clear();
      if(state.currentTab==='mappings')renderMappings();
      toast(message,true);
    }
  }
  function mappingKey(m) { return JSON.stringify([m.input,m.output]); }
  function updateMappingSelectionToolbar() {
    const count=state.selectedMappings.size;
    const n=$('mappingSelectionCount'), bulk=$('mappingBulkButton');
    if(n)n.textContent=`${count} selected`;
    if(bulk){bulk.disabled=!count;bulk.textContent=`＋ Propose selected rules (${count})`;}
  }
  function mappingOperationOptions() {
    // Only trained operations may be selected; keep the order in EM.cfg.
    const options=[...new Set(state.mappingOperations||[])];
    // The backend should supply a complete list from training_config.json.
    // If another project/model is loaded while a filter is selected, do not
    // insert a stale operation into the new project's selector.
    return '<option value="">All Operations</option>'+options
      .filter(op=>/^\d+->\d+$/.test(op))
      .map(op=>{
        const [g,p]=op.split('->');
        const label=`${g} → ${p==='0'?state.emptySymbol:p}`;
        return `<option value="${escape(op)}">${escape(label)}</option>`;
      }).join('');
  }
  function renderMappings() {
    // Preserve caret and focus when a server response refreshes the mapping list.
    const activeFilterId=document.activeElement?.id;
    const textFilterFocused=['mappingSearch','mappingProbThreshold','mappingMinExpected'].includes(activeFilterId);
    const selection=textFilterFocused ? [document.activeElement.selectionStart,document.activeElement.selectionEnd] : null;
    const placeholders={either:'Search exact grapheme or phoneme (e.g. ea)',grapheme:'Grapheme (e.g. ea)',output:`Output (e.g. ${state.emptySymbol})`,evidence:'Evidence word (e.g. teacher)'};
    const draft=mappingDraft();
    $('tabToolbar').innerHTML=`<div class="helptext"><b>Learned correspondences (EM).</b> Probabilities are evidence, not approved G2P rules. Filter before proposing rules.</div>
      <div class="toolbar-inline mapping-search-toolbar"><select id="mappingScope" class="field" aria-label="Search in" title="Either side matches an exact grapheme or phoneme sequence. Evidence Word searches example-word substrings."><option value="either">Either side</option><option value="grapheme">Grapheme</option><option value="output">Phoneme / Output</option><option value="evidence">Evidence Word</option></select><input id="mappingSearch" class="field" type="search" aria-label="Search correspondence" placeholder="${escape(placeholders[draft.mappingScope])}" value="${escape(draft.mappingSearch)}"><select id="mappingOperation" class="field" aria-label="EM operation">${mappingOperationOptions()}</select></div>
      <div class="mapping-criteria" aria-label="EM mapping selection filters">
        <div class="mapping-criteria-main"><label for="mappingProbThreshold">Probability</label><select id="mappingProbOperator" class="field" aria-label="Probability comparison"><option value="gte">≥</option><option value="gt">&gt;</option><option value="lte">≤</option><option value="lt">&lt;</option><option value="eq">=</option></select><input id="mappingProbThreshold" class="field" type="text" inputmode="decimal" aria-label="Probability threshold percent" value="${escape(draft.mappingProbThreshold??'')}" placeholder="All"><span class="mapping-unit">%</span><label for="mappingMinExpected" class="mapping-criteria-count">Min. expected count</label><input id="mappingMinExpected" class="field" type="text" inputmode="decimal" aria-label="Minimum expected count" value="${escape(draft.mappingMinExpected??'')}" placeholder="All"><label for="mappingSortMode" class="mapping-criteria-sort">Sort</label><select id="mappingSortMode" class="field" aria-label="Mapping sort"><option value="expected">Expected count ↓ · Probability ↓</option><option value="probability">Probability ↓ · Expected count ↓</option></select></div>
        <div class="mapping-criteria-footer"><label class="mapping-criteria-checkbox"><input type="checkbox" id="mappingExcludeExisting" ${draft.mappingExcludeExisting?'checked':''}> Exclude direct rules and FORBIDs already in Rulipop</label><span id="mappingFilterHelp" class="mapping-filter-help">Filters apply automatically · Empty numeric fields mean All</span><span id="mappingFilterPending" class="mapping-filter-pending" aria-live="polite" hidden>Updating results…</span><div class="mapping-criteria-actions"><button type="button" id="mappingResetFilters" class="mini-btn">Reset filters</button></div></div>
      </div>
      <div class="mapping-bulk-toolbar"><span id="mappingSelectionCount">0 selected</span><button class="mini-btn" id="mappingSelectShown" type="button" title="Select every mapping on this page only (up to 50). Replaces selections from other pages.">Select all shown</button><button class="mini-btn" id="mappingClearSelected" type="button">Clear selection</button><button class="mini-btn primary-mini" id="mappingBulkButton" type="button" disabled>＋ Propose selected rules (0)</button></div>`;
    $('tabContent').innerHTML='<div id="mappingsList"></div>';
    $('mappingScope').value=draft.mappingScope;
    $('mappingOperation').value=draft.mappingOperation;
    $('mappingProbOperator').value=draft.mappingProbOperator;
    // The visible Sort choice always matches the server-side sorting criterion.
    $('mappingSortMode').value=draft.mappingSortMode;
    mappingShowPending();
    if(textFilterFocused){
      const input=$(activeFilterId);input?.focus({preventScroll:true});
      if(input && selection && selection[0]!==null)input.setSelectionRange(...selection);
    } else if(['mappingScope','mappingOperation','mappingProbOperator',
      'mappingSortMode','mappingExcludeExisting'].includes(activeFilterId)) {
      $(activeFilterId)?.focus({preventScroll:true});
    }
    $('mappingSearch').addEventListener('input',e=>mappingUpdateDraft('mappingSearch',e.target.value));
    $('mappingScope').addEventListener('change',e=>mappingApplyQuickFilter('mappingScope',e.target.value));
    $('mappingOperation').addEventListener('change',e=>mappingApplyQuickFilter('mappingOperation',e.target.value));
    $('mappingProbOperator').addEventListener('change',e=>mappingApplyQuickFilter('mappingProbOperator',e.target.value));
    $('mappingProbThreshold').addEventListener('input',e=>mappingUpdateDraft('mappingProbThreshold',e.target.value));
    $('mappingMinExpected').addEventListener('input',e=>mappingUpdateDraft('mappingMinExpected',e.target.value));
    $('mappingSortMode').addEventListener('change',e=>mappingApplyQuickFilter('mappingSortMode',e.target.value));
    $('mappingExcludeExisting').addEventListener('change',e=>mappingApplyQuickFilter('mappingExcludeExisting',e.target.checked));
    $('mappingResetFilters').addEventListener('click',resetMappingFilters);
    // Enter applies immediately, without waiting for the 380 ms debounce.
    ['mappingSearch','mappingProbThreshold','mappingMinExpected'].forEach(id=>{
      $(id).addEventListener('keydown',e=>{
        if(e.key==='Enter' && !e.isComposing){e.preventDefault();applyMappingFilters(true);}
      });
    });
    $('mappingSelectShown').addEventListener('click',()=>{
      // A batch belongs to the current page, never to hidden pages. Clearing
      // previous selections prevents accidental cross-page batches > 50.
      state.selectedMappings.clear();
      for(const m of state.mappings)state.selectedMappings.set(mappingKey(m),m);
      renderMappings();
      if(state.selectedMappings.size)toast(`Selected all ${state.selectedMappings.size} mapping(s) shown on this page.`);
    });
    $('mappingClearSelected').addEventListener('click',()=>{state.selectedMappings.clear();renderMappings();});
    $('mappingBulkButton').addEventListener('click',openBulkRuleDialog);
    const body=$('mappingsList');
    if(!state.mappingAvailable) {body.innerHTML='<div class="empty">'+escape(state.mappingMessage||'No EM model in this project. Click Train EM to discover mappings.')+'</div>';updateMappingSelectionToolbar();return;}
    const rows=state.mappings;
    const total=Number(state.mappingCount)||0;
    const pageSize=Number(state.mappingPageSize)||50;
    const offset=Number(state.mappingOffset)||0;
    const pages=Math.max(1,Math.ceil(total/pageSize));
    const page=Math.min(pages,Math.floor(offset/pageSize)+1);
    const first=rows.length?offset+1:0, last=offset+rows.length;
    const pager=`<nav class="mapping-pager" aria-label="EM mappings pages">
      <button type="button" class="mini-btn" data-mapping-page="first" ${page<=1?'disabled':''} aria-label="First mapping page">« First</button>
      <button type="button" class="mini-btn" data-mapping-page="prev" ${page<=1?'disabled':''} aria-label="Previous mapping page">‹ Previous</button>
      <label>Page <input type="number" id="mappingPageNumber" min="1" max="${pages}" value="${page}" aria-label="Mapping page number"> of ${pages}</label>
      <button type="button" class="mini-btn" data-mapping-page="go" aria-label="Go to mapping page">Go</button>
      <button type="button" class="mini-btn" data-mapping-page="next" ${page>=pages?'disabled':''} aria-label="Next mapping page">Next ›</button>
      <button type="button" class="mini-btn" data-mapping-page="last" ${page>=pages?'disabled':''} aria-label="Last mapping page">Last »</button>
    </nav>`;
    const oldSnapshotNotice=state.emStale
      ? `<div class="snapshot-outdated" role="status">Previous EM snapshot (outdated). Search, filters and rule proposals remain available. Probabilities and evidence counts were learned from the previous training corpus; retrain only if you need updated results. Detailed GOLD evidence requires a matching training corpus.</div>`
      : '';
    body.innerHTML=oldSnapshotNotice+`<div class="summary-note">Showing ${first.toLocaleString('en-US')}–${last.toLocaleString('en-US')} of ${total.toLocaleString('en-US')} matching correspondence(s) · ${state.mappingSortMode==='probability'?'Probability ↓, then Expected count ↓':'Expected count ↓, then Probability ↓'}. Select up to 50 mappings per batch.</div>${pager}`+
       (rows.length?rows.map((m,i)=>`<div class="mapping-item"><div class="mapping-row"><label class="mapping-choice"><input type="checkbox" data-select-mapping="${i}" aria-label="Select mapping #${offset+i+1}: ${escape(m.input)} to ${escape(m.output)}" ${state.selectedMappings.has(mappingKey(m))?'checked':''}><span class="mapping-index" title="Mapping #${offset+i+1} in the current filtered results">#${offset+i+1}</span><span class="mapping-pair">${escape(m.input)} → ${escape(m.output)}</span></label>${m.rule_status&&m.rule_status!=='none'?`<span class="mapping-rule-status ${escape(m.rule_status)}" title="${escape(m.rule_status==='direct'?'An unconditional Rulipop rule with this literal mapping is present.':m.rule_status==='contextual'?'A contextual Rulipop instruction for this pair exists; corpus coverage is not confirmed.':'A FORBID instruction for this pair exists.')}">${escape(m.rule_status==='direct'?'Rule in Rulipop':m.rule_status==='contextual'?'Context rule':'FORBID in Rulipop')}</span>`:''}<span class="mapping-metrics"><span class="badge-info" title="EM probability">${(m.probability*100).toFixed(2)}%</span><span class="mapping-expected" title="EM expected count (not number of distinct words)">Count: ${escape(mappingExpectedLabel(m.expected))}</span></span></div><div class="mapping-meta">${escape(m.operation)} · EM evidence; not an approved linguistic rule</div><div class="mapping-evidence">${escape(m.examples||'No example evidence available.')}</div><div class="mapping-actions"><button class="mini-btn" data-propose="${i}" data-kind="rule">＋ Propose Rule</button><button class="mini-btn" data-propose="${i}" data-kind="forbid">⊘ Propose Forbid</button><button class="mini-btn" type="button" data-gold-evidence="${i}" aria-expanded="false" ${state.emStale?'disabled title="Historical EM counts cannot be safely paired with a changed GOLD corpus. Retrain to view full per-word GOLD evidence."':'title="Show all per-word EM contributions with GOLD pronunciations"'}>Show GOLD evidence</button></div><div class="mapping-gold-detail" hidden></div></div>`).join(''):'<div class="empty">No correspondences match this filter.</div>');
    body.querySelectorAll('[data-mapping-page]').forEach(btn=>btn.addEventListener('click',()=>{
      const action=btn.dataset.mappingPage;
      let dest=page;
      if(action==='first')dest=1;
      else if(action==='prev')dest=page-1;
      else if(action==='next')dest=page+1;
      else if(action==='last')dest=pages;
      else if(action==='go')dest=Number($('mappingPageNumber')?.value);
      if(!Number.isInteger(dest) || dest<1 || dest>pages){toast(`Choose a page from 1 to ${pages}.`,true);return;}
      if(dest===page)return;
      state.mappingOffset=(dest-1)*pageSize;
      $('tabContent').scrollTop=0;
      loadMappings();
    }));
    $('mappingPageNumber')?.addEventListener('keydown',e=>{
      if(e.key==='Enter'){e.preventDefault();body.querySelector('[data-mapping-page="go"]')?.click();}
    });
    body.querySelectorAll('[data-propose]').forEach(btn=>btn.addEventListener('click',()=>openRuleDialog(rows[+btn.dataset.propose],btn.dataset.kind)));
    // 066L: load full EM diagnostics on demand, without confusing spelling
    // matches with posterior alignment evidence. Keep large lists scrollable.
    body.querySelectorAll('[data-gold-evidence]').forEach(button=>button.addEventListener('click',async()=>{
      const m=rows[Number(button.dataset.goldEvidence)];
      const card=button.closest('.mapping-item');
      const panel=card?.querySelector('.mapping-gold-detail');
      if(!m || !panel)return;
      if(!panel.hidden){panel.hidden=true;button.setAttribute('aria-expanded','false');return;}
      panel.hidden=false;
      button.setAttribute('aria-expanded','true');
      button.disabled=true;
      panel.innerHTML='<div class="mapping-gold-loading">Loading GOLD evidence…</div>';
      try{
        const query=new URLSearchParams({input:m.input,output:m.output});
        const detail=await api('/api/mappings/evidence?'+query.toString());
        if(!panel.isConnected || panel.hidden)return;
        if(!detail.available){
          panel.innerHTML=`<div class="mapping-gold-head"><strong>GOLD evidence — ${escape(m.input)} → ${escape(m.output)}</strong><button class="mini-btn" type="button" data-close-mapping-details>Close Details</button></div><p class="mapping-gold-notice">${escape(detail.reason||'Per-word evidence is unavailable.')}</p>`;
        }else{
          const examples=Array.isArray(detail.rows)?detail.rows:[];
          const missing=examples.filter(r=>!r.gold).length;
          const summary=`${examples.length.toLocaleString('en-US')} word(s) with EM contribution`;
          panel.innerHTML=`<div class="mapping-gold-head"><strong>GOLD evidence — ${escape(m.input)} → ${escape(m.output)}</strong><button class="mini-btn" type="button" data-close-mapping-details>Close Details</button></div><div class="mapping-gold-subtitle">${summary} · Expected count per word, not frequency</div>`+
            (missing?`<p class="mapping-gold-notice">${missing} diagnostic word(s) could not be found in the current GOLD corpus.</p>`:'')+
            (examples.length?`<div class="mapping-gold-scroll" role="region" aria-label="GOLD examples for ${escape(m.input)} to ${escape(m.output)}" tabindex="0"><table class="mapping-gold-table"><thead><tr><th class="result-index-heading" scope="col" title="Position in GOLD evidence">#</th><th>Word</th><th>GOLD pronunciation</th><th>EM count</th></tr></thead><tbody>${examples.map((r,i)=>`<tr><td class="result-index" title="GOLD evidence #${i+1}">#${i+1}</td><td>${escape(r.word)}</td><td class="mapping-gold-phones">${r.gold?escape(r.gold):'<span class="pronunciation-unavailable">Unavailable</span>'}</td><td title="${escape(r.expected)}">${escape(mappingExpectedLabel(r.expected))}</td></tr>`).join('')}</tbody></table></div>`:'<p class="mapping-gold-notice">The diagnostic report contains no word contributions for this mapping.</p>')+
            `<div class="mapping-gold-bottom"><button class="mini-btn" type="button" data-copy-mapping-gold ${examples.every(r=>!r.gold)?'disabled':''}>Copy GOLD examples (${examples.length-missing})</button><span>TSV · word + GOLD transcription · all available rows</span></div>`;
          const copy=panel.querySelector('[data-copy-mapping-gold]');
          copy?.addEventListener('click',async()=>{
            const available=examples.filter(r=>r.gold);
            const content=available.map(r=>r.word+'\t'+r.gold).join('\n');
            if(!content)return;
            const fallback=()=>{
              const field=document.createElement('textarea');
              field.value=content;field.setAttribute('readonly','');
              field.style.cssText='position:fixed;left:-9999px;top:0;opacity:0';
              document.body.appendChild(field);
              const focus=document.activeElement;
              try{field.focus();field.select();if(!document.execCommand('copy'))throw new Error('Clipboard permission unavailable');}
              finally{field.remove();focus?.focus?.({preventScroll:true});}
            };
            try{
              if(navigator.clipboard?.writeText){try{await navigator.clipboard.writeText(content);}catch(_){fallback();}}
              else fallback();
              toast(`Copied ${available.length} GOLD word(s) as TSV.`);
            }catch(err){toast('Cannot copy GOLD examples: '+err.message,true);}
          });
        }
        panel.querySelector('[data-close-mapping-details]')?.addEventListener('click',()=>{
          panel.hidden=true;button.setAttribute('aria-expanded','false');button.focus({preventScroll:true});
        });
      }catch(error){
        if(panel.isConnected){
          panel.innerHTML=`<div class="mapping-gold-head"><strong>GOLD evidence</strong><button class="mini-btn" type="button" data-close-mapping-details>Close Details</button></div><p class="mapping-gold-notice">${escape(error.message||'Cannot load EM diagnostics.')}</p>`;
          panel.querySelector('[data-close-mapping-details]')?.addEventListener('click',()=>{panel.hidden=true;button.setAttribute('aria-expanded','false');});
        }
      }finally{if(button.isConnected)button.disabled=false;}
    }));
    body.querySelectorAll('[data-select-mapping]').forEach(input=>input.addEventListener('change',()=>{
      const m=rows[+input.dataset.selectMapping],k=mappingKey(m);
      if(input.checked){
        if(state.selectedMappings.size>=50){input.checked=false;toast('You can propose up to 50 rules at once.',true);return;}
        state.selectedMappings.set(k,m);
      }else state.selectedMappings.delete(k);
      updateMappingSelectionToolbar();
    }));
    updateMappingSelectionToolbar();
  }
  async function openBulkRuleDialog() {
    if(state.assistantLock)return;
    if(!state.selectedMappings.size)return;
    if(!(await ensureSaved()))return;
    const instructions=[...state.selectedMappings.values()].map(m=>m.input+' -> '+m.output);
    state.dialog={type:'bulkRule'};
    commonDialog('Propose selected rules',
      'Review and edit the instructions below. All rules are validated together and saved in one operation; if any is invalid, none will be saved.',
      `<label for="proposalBatchText">Rulipop rules (one instruction per line)</label><div class="proposal-sort-row"><button id="sortProposalsAZ" type="button" class="mini-btn">Sort proposals A–Z</button></div><textarea id="proposalBatchText" class="batch-rule-editor" spellcheck="false">${escape(instructions.join('\n'))}</textarea><div class="small-print">Sorting changes this proposed batch only. It never reorders existing Rulipop rules, whose order can affect precedence. EM probabilities are not proof of a linguistic rule.</div>`);
    $('sortProposalsAZ').addEventListener('click',()=>{
      const proposals=$('proposalBatchText').value.split('\n').map(x=>x.trim()).filter(Boolean);
      proposals.sort((a,b)=>a.localeCompare(b,'en',{sensitivity:'base'}));
      $('proposalBatchText').value=proposals.join('\n');
      $('proposalBatchText').dispatchEvent(new Event('input',{bubbles:true}));
    });
    $('dialogPreview').style.display='none';
    $('dialogAccept').disabled=false;
    $('dialogAccept').textContent=`Add ${instructions.length} rules`;
    $('proposalBatchText').addEventListener('input',()=>{
      const n=$('proposalBatchText').value.split('\n').filter(s=>s.trim()).length;
      $('dialogAccept').textContent=`Add ${n} rules`;
      $('dialogAccept').disabled=n<1||n>50;
    });
    $('dialogAccept').onclick=async()=>{
      if(!(await ensureSaved()))return;
      const proposed=$('proposalBatchText').value.split('\n').map(s=>s.trim()).filter(Boolean);
      if(!proposed.length||proposed.length>50){toast('Select between 1 and 50 rules.',true);return;}
      $('dialogAccept').disabled=true;
      try {
        const rules=await api('/api/file/rules');
        const result=await api('/api/rules/batch/accept',{method:'POST',body:JSON.stringify({instructions:proposed,expected_sha:rules.sha})});
        closeDialog();state.selectedMappings.clear();applyResult(result.result);
        if(state.activeFile==='rules'){state.activeFile=null;await openFile('rules');}
        if(state.currentTab==='mappings')await loadMappings();
        toast(`${result.added} rules added and evaluated. You can continue exploring EM mappings.`);
      }catch(err){toast(err.message,true);$('dialogAccept').disabled=false;}
    };
  }
  function diagnosticTarget(d) {
    if(!d || !Number.isInteger(Number(d.line)) || Number(d.line) < 1) return null;
    const filename=String(d.file||'').split(/[\\/]/).pop().toLocaleLowerCase();
    if(!filename)return null;
    return state.fileTree.find(f=>String(f.name).toLocaleLowerCase()===filename) || null;
  }
  async function openDiagnostic(d) {
    const target=diagnosticTarget(d);
    if(!target)return;
    // openFile already protects unsaved edits; never bypass its confirmation.
    if(state.activeFile!==target.key)await openFile(target.key);
    if(state.activeFile!==target.key)return;
    if(state.config){
      toast('Configuration opened. Source-line selection is available for text files.');
      return;
    }
    if(!selectSourceLine(Number(d.line)))toast('The diagnostic line is outside the current file. Revalidate your changes.',true);
  }
  // Shared source-line navigation for Diagnostics and the floating RRA.
  function selectSourceLine(line){
    const editor=$('sourceText');
    const lines=editor.value.split('\n');
    if(!Number.isInteger(line)||line<1||line>lines.length)return false;
    let offset=0;
    for(let i=0;i<line-1;i++)offset+=lines[i].length+1;
    editor.focus();
    editor.setSelectionRange(offset,offset+lines[line-1].length);
    scrollFindMatchIntoView(offset);
    $('lineNumbers').scrollTop=editor.scrollTop;
    updateEditorStatus();scheduleWorkspaceUI();
    return true;
  }
  function renderDiagnostics() {
    const r=state.result;
    const items=(r?.diagnostics||[]).filter(d=>d.severity!=='INFO').slice();
    if(state.corpusValidation && !state.corpusValidation.valid) {
      const corpusErrors=(state.corpusValidation.diagnostics||[]).filter(d=>d.severity==='ERROR');
      items.unshift(...corpusErrors);
    }
    if(state.pipelineError)items.unshift(state.pipelineError);
    if(!r && !items.length) {$('diagnosticsSummary').innerHTML='<p class="helptext">No diagnostics available</p>';$('diagnosticsContent').innerHTML='<div class="empty">Run Validate Corpus or Evaluate Rules to check for problems.</div>';return;}
    const counts={ERROR:items.filter(d=>d.severity==='ERROR').length,WARNING:items.filter(d=>d.severity==='WARNING').length};
    const hasErrors=counts.ERROR>0 || r?.valid===false;
    $('diagnosticsSummary').innerHTML=`<p class="helptext">Structural errors stop compilation. Word-level warnings identify where a linguist might intervene. Double-click a diagnostic to select its source line.</p><div class="summary-note">${counts.ERROR} errors · ${counts.WARNING} warnings · ${hasErrors?'Fix errors before running.':'Rules are executable.'}</div>`;
    $('diagnosticsContent').innerHTML=
        (items.length ? items.map((d,i)=>{
          const target=diagnosticTarget(d);
          return `<div class="diag-item ${escape(d.severity)}${target?' diag-navigable':''}" data-diagnostic-index="${i}" ${target?'tabindex="0" role="button" title="Double-click to open '+escape(target.name)+' at line '+escape(d.line)+'"':''}><b>${escape(d.severity)}</b> <span class="diag-code">${escape(d.code)}</span> · ${escape(d.file||'G2P')} line ${escape(d.line??'—')}<div>${escape(d.message)}</div>${d.source?`<pre class="diag-source">${escape(d.source)}</pre>`:''}${d.advice?`<div class="muted">${escape(d.advice)}</div>`:''}${d.technical?`<details class="diag-technical"><summary>Technical details</summary><pre>${escape(d.technical)}</pre></details>`:''}${d.word?`<div class="overline">Word: ${escape(d.word)}</div>`:''}${target?'<div class="diag-jump-hint">Double-click to open and select this line ↗</div>':''}</div>`;
        }).join(''):'<div class="empty">No errors or warnings in this evaluation. ✓</div>');
    // Bind after rendering. The source text is escaped, never treated as HTML.
    $('diagnosticsContent').querySelectorAll('.diag-navigable').forEach(el=>{
      const d=items[Number(el.dataset.diagnosticIndex)];
      el.addEventListener('dblclick',()=>openDiagnostic(d));
      el.addEventListener('keydown',event=>{
        if(event.key==='Enter' || event.key===' '){event.preventDefault();openDiagnostic(d);}
      });
    });
  }
  // Preview 0.2.48 / Hotfix 066E: evaluation history is stored as aware UTC ISO 8601.
  // Convert only for display, using the browser/Ubuntu timezone. Never rewrite
  // history.json, and do not assume a timezone for legacy naive date strings.
  function formatRevisionDate(value) {
    if (typeof value !== 'string' || !value.trim()) return 'Revision';
    const stamp = value.trim();
    const fallback = stamp.slice(0, 16).replace('T', ' ');
    if (!/(?:Z|[+-]\d{2}:\d{2})$/i.test(stamp)) return fallback;
    const instant = new Date(stamp);
    if (!Number.isFinite(instant.getTime())) return fallback;
    const fields = new Intl.DateTimeFormat('en-US', {
      year: 'numeric', month: '2-digit', day: '2-digit',
      hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
    }).formatToParts(instant);
    const part = type => fields.find(field => field.type === type)?.value;
    return `${part('year')}-${part('month')}-${part('day')} ${part('hour')}:${part('minute')}`;
  }
  // 066BU: legacy history saved coverage (rounded to two decimals), not
  // INCORRECT. Only infer the count when all compatible counts agree.
  function historyIncorrect(r) {
    const {total,gold,correct,coverage,incorrect}=r;
    const count=v=>Number.isSafeInteger(v)&&v>=0;
    if(!count(gold)||!count(correct)||correct>gold)return null;
    if(count(incorrect)&&incorrect<=gold-correct)return incorrect;
    if(incorrect!==undefined&&incorrect!==null)return null;
    if(gold===correct)return 0;
    if(!count(total)||total<gold||total===0||!Number.isFinite(coverage)||coverage<0||coverage>100)return null;
    // Include both rounding endpoints conservatively; ties may make a legacy
    // value ambiguous. Never count NO_GOLD, UNCOVERED or CONFLICT as INCORRECT.
    const low=Math.max(correct,Math.ceil((coverage-.005)*total/100-1e-9));
    const high=Math.min(total,Math.floor((coverage+.005)*total/100+1e-9));
    if(low>high)return null;
    const minIncorrect=Math.max(0,low-(total-gold)-correct);
    const maxIncorrect=Math.min(gold-correct,high-correct);
    return minIncorrect===maxIncorrect?minIncorrect:null;
  }
  function renderProgress() {
    if(state.currentTab==='evaluation')renderRuleEvaluationEvidence();
    const chart=$('progressHistory'),list=$('revisionHistory');
    if(!chart||!list)return;
    const rows=state.history||[];
    $('revisionCount').textContent=rows.length?`· ${rows.length}`:'';
    if(!rows.length) {
      chart.innerHTML='<div class="empty">No rule evaluations recorded yet. Use Evaluate Rules to begin an accuracy history.</div>';
      list.innerHTML='<div class="empty">Revisions with dates and correct and incorrect GOLD words will appear here.</div>';
      return;
    }
    // Word-level accuracy and token-level PER have different denominators.
    // A dedicated PER scale keeps small changes visible and allows PER > 100%.
    const mode=state.historyMetric==='per'?'per':'words';
    const w=330,h=126,pad=15,left=mode==='per'?38:pad;
    const values=rows.map(r=>{
      const incorrect=historyIncorrect(r);
      const per=perValue(r.per_edit_count,r.per_reference_phonemes,r.per_on_completed);
      return {r,incorrect,incorrectPct:incorrect!==null&&r.gold>0?100*incorrect/r.gold:null,per};
    });
    const maxPER=Math.max(0,...values.map(v=>v.per??0));
    const perStep=maxPER>0?10**Math.floor(Math.log10(maxPER/4)):0.25;
    const perAxis=Math.max(perStep*4,Math.ceil(maxPER/(perStep*4))*perStep*4);
    const axis=mode==='per'?perAxis:100;
    const series=(getValue,getTip,kind)=>{
      const segments=[];let segment=[];const dots=[];
      values.forEach((v,i)=>{
        const percent=getValue(v);
        if(!Number.isFinite(percent)||percent<0||percent>axis){if(segment.length)segments.push(segment);segment=[];return;}
        const x=left+(rows.length===1?0:i/(rows.length-1)*(w-pad-left));
        const y=h-pad-percent/axis*(h-pad*2);
        segment.push(x.toFixed(1)+','+y.toFixed(1));
        const tip=`${formatRevisionDate(v.r.date)} · ${getTip(v,percent)}`;
        dots.push(`<circle cx="${x}" cy="${y}" r="${kind==='incorrect'?2.2:2.8}" class="chart-dot chart-${kind}"><title>${escape(tip)}</title></circle>`);
      });
      if(segment.length)segments.push(segment);
      return segments.filter(s=>s.length>1).map(s=>`<polyline points="${s.join(' ')}" class="chart-path chart-${kind}"/>`).join('')+dots.join('');
    };
    const perDetails=r=>Number.isSafeInteger(r.per_edit_count)&&Number.isSafeInteger(r.per_reference_phonemes)&&r.per_reference_phonemes>0?`${fmt(r.per_edit_count)} edits / ${fmt(r.per_reference_phonemes)} GOLD phonemes`:'';
    const perText=v=>formatPER(v.r.per_edit_count,v.r.per_reference_phonemes,v.r.per_on_completed);
    const coverageText=r=>Number.isFinite(r.coverage)?`${fmt(r.coverage)}%`:'—';
    const correctSeries=()=>series(v=>v.r.accuracy,(v,p)=>`${v.r.correct}/${v.r.gold} correct (${fmt(p)}%)`,'correct');
    const incorrectSeries=()=>series(v=>v.incorrectPct,(v,p)=>`${v.incorrect}/${v.r.gold} incorrect (${fmt(p)}%)`,'incorrect');
    const perSeries=()=>series(v=>v.per,(v,p)=>`PER ${perText(v)}${perDetails(v.r)?' · '+perDetails(v.r):''} · Coverage ${coverageText(v.r)}`,'per');
    const grid=(mode==='per'?[0,1,2,3,4]:[0,4]).map(i=>{
      const y=h-pad-i/4*(h-pad*2);
      const label=mode==='per'?`<text x="${left-4}" y="${y+3}" class="history-axis-label" text-anchor="end">${escape(fmt(axis*i/4))}%</text>`:'';
      return `<line x1="${left}" y1="${y}" x2="${w-pad}" y2="${y}" class="chart-grid"/>${label}`;
    }).join('');
    const svg=`<svg viewBox="0 0 ${w} ${h}" role="img" aria-label="${mode==='per'?'Phoneme error rate':'Correct and incorrect GOLD percentages'} by evaluation revision">${grid}${mode==='per'?perSeries():correctSeries()+incorrectSeries()}</svg>`;
    const available=values.filter(v=>v.per!==null).length;
    chart.innerHTML=`<div class="progress-history-heading"><strong>${mode==='per'?'Phoneme error rate by evaluation revision':'Correct and incorrect by evaluation revision'}</strong><span>${rows.length} revision(s)</span></div><div class="history-chart-legend"><label for="historyMetric">Chart</label><select id="historyMetric" aria-label="History chart metric"><option value="words" ${mode==='words'?'selected':''}>Correct / Incorrect</option><option value="per" ${mode==='per'?'selected':''}>Phoneme error rate (PER)</option></select>${mode==='per'?`<span class="history-per">● PER</span><span class="muted">${available} / ${rows.length} revisions with PER</span>`:'<span class="history-correct">● Correct</span><span class="history-incorrect">● Incorrect</span><span class="muted">% of GOLD</span>'}</div><div class="mini-chart">${svg}</div><p class="helptext">${mode==='per'?'PER uses complete GOLD pronunciations only. Check coverage alongside PER; missing historical values are shown as gaps, not zero.':'A point is saved when rules, exceptions or GOLD change. Incorrect excludes UNCOVERED and CONFLICT. A dash or gap means the historical count is unavailable. This is not EM training progress.'}</p>`;
    $('historyMetric')?.addEventListener('change',event=>{state.historyMetric=event.target.value;const top=list.scrollTop;renderProgress();list.scrollTop=top;$('historyMetric')?.focus();});
    list.innerHTML=values.slice().reverse().map(v=>{const {r,incorrect,incorrectPct}=v;return `<div class="history-row"><span>${escape(formatRevisionDate(r.date))} <small class="muted">· ${escape(r.correct)}/${escape(r.gold)} correct · <span class="history-incorrect">${incorrect===null?'—':escape(incorrect)+'/'+escape(r.gold)} incorrect</span>${perDetails(r)?' · '+escape(perDetails(r)):''}</small></span><span class="history-percentages"><strong class="history-correct">${r.accuracy==null?'—':fmt(r.accuracy)+'%'} correct</strong><strong class="history-incorrect">${incorrectPct===null?'—':fmt(incorrectPct)+'%'} incorrect</strong><strong class="history-per">PER ${perText(v)}</strong><span class="muted">Coverage ${coverageText(r)}</span></span></div>`;}).join('');
  }
  function openEvaluationHistory(){
    const dialog=$('evaluationHistoryDialog');
    renderProgress();
    if(!dialog.open)dialog.showModal();
    $('evaluationHistoryClose').focus();
  }
  function closeDialog(){state.dialog=null;$('dialogOverlay').classList.add('hidden');$('dialogPreview').style.display='';}
  function commonDialog(title,message,body,previewButton='Preview impact') {
    $('dialogTitle').textContent=title;
    $('dialogMessage').textContent=message;
    $('dialogBody').innerHTML=body;
    $('dialogOverlay').classList.remove('hidden');
    $('dialogPreview').textContent=previewButton;
    $('dialogAccept').textContent='Accept change';
    $('dialogAccept').disabled=true;
  }
  async function openRuleDialog(m,kind){
    if(state.assistantLock)return;
    // An EM mapping is evidence, not an approved rule. Never write to the
    // Rulipop file from this dialog: the linguist chooses the paste position.
    const proposal=(kind==='forbid'?'FORBID ':'')+m.input+' -> '+m.output;
    const copyLabel=kind==='forbid'?'Copy Forbid':'Copy Rule';
    state.dialog={type:'rule'};
    const activeRuleDialog=state.dialog;
    commonDialog(kind==='forbid'?'Propose Forbid':'Propose Rule',
      'Review the Rulipop instruction, then copy it and paste it wherever you prefer in G2P_Rules.rlp. Preview impact is optional.',
      `<label for="proposalText">Rulipop instruction</label><textarea id="proposalText" spellcheck="false">${escape(proposal)}</textarea><div id="dialogImpact" class="small-print">${copyLabel} checks the saved Rulipop rules and copies this instruction. Nothing is added automatically.</div>`);
    $('dialogAccept').textContent=copyLabel;
    $('dialogAccept').disabled=false;
    $('dialogPreview').onclick=async()=>{
      if(state.dirty){toast('Save your current editor changes before previewing an instruction.',true);return;}
      try {
        const instruction=$('proposalText').value.trim();
        const r=await api('/api/rule/preview',{method:'POST',body:JSON.stringify({instruction})});
        if(state.dialog!==activeRuleDialog)return;
        if(r.valid){
          // The 066BL server returned partial reach and improved/worsened only.
          // Rendering missing metrics as zero falsely marks dangerous rules safe.
          // Explicitly reject mismatched or incomplete preview responses.
          const countKeys=['correct','incorrect','uncovered','conflicts','complete'];
          const isCount=n=>typeof n==='number' && Number.isSafeInteger(n) && n>=0;
          const before=r.before, after=r.after;
          const hasCounts=before && after && countKeys.every(k=>isCount(before[k]) && isCount(after[k]));
          const previewCompatible=r.impact_schema_version===2 && isCount(r.gold_words)
            && r.gold_words>0 && hasCounts
            && isCount(r.improved) && isCount(r.worsened) && isCount(r.new_incorrect)
            && before.correct+before.incorrect+before.uncovered+before.conflicts===r.gold_words
            && after.correct+after.incorrect+after.uncovered+after.conflicts===r.gold_words
            && before.correct+before.incorrect===before.complete
            && after.correct+after.incorrect===after.complete
            && Array.isArray(r.examples);
          if(!previewCompatible){
            $('dialogImpact').innerHTML=`<div class="impact-review impact-incompatible" role="alert">
              <h3>Preview impact unavailable — Python server needs restarting</h3>
              <p>The server returned an older or incomplete evaluation format. <b>No impact metrics can be trusted from this response.</b></p>
              <p>Save your project, stop the SweetG2P Python server with <code>Ctrl+C</code>, start it again, and reload Chrome with <code>Ctrl+Shift+R</code>. Then run Preview impact again.</p>
              <p class="small-print">No rules or GOLD files were changed. Never interpret missing data as zero errors.</p>
            </div>`;
            return;
          }
          const metric=(label,key)=>{
            const before=Number(r.before?.[key]||0),after=Number(r.after?.[key]||0),delta=after-before;
            const harmful=key==='incorrect'||key==='uncovered'||key==='conflicts';
            const color=delta===0?'':((delta>0)===harmful?'impact-bad':'impact-good');
            return `<div class="impact-metric"><small>${escape(label)}</small><div>${fmt(before)} <span>→</span> <strong>${fmt(after)}</strong><b class="${color}">${delta>0?'+':''}${fmt(delta)}</b></div></div>`;
          };
          const warn=Number(r.new_incorrect||0)>0 || Number(r.worsened||0)>0;
          const examples=(r.examples||[]).map(x=>{
            const label=({regression:'Regression',new_incorrect:'New incorrect',improved:'New exact',other:'Other change'})[x.kind]||'Changed';
            return `<tr class="impact-row-${escape(x.kind)}"><td>${escape(x.word)}</td><td>${escape(x.gold)}</td><td>${escape(x.before)}</td><td>${escape(x.after)}</td><td>${escape(label)}</td></tr>`;
          }).join('');
          $('dialogImpact').innerHTML=`<section class="impact-review"><h3>Preview impact — Full GOLD evaluation</h3>
            <div class="impact-metrics-grid">${metric('Exact matches','correct')}${metric('Incorrect','incorrect')}${metric('Uncovered','uncovered')}${metric('Complete coverage','complete')}</div>
            <div class="impact-risk ${warn?'impact-warning':'impact-positive'}"><strong>${warn?'Review carefully: new incorrect predictions detected.':'No new incorrect predictions or regressions detected.'}</strong>
            <p>+${fmt(r.improved)} newly exact · ${fmt(r.worsened)} previously correct lost · <b>${fmt(r.new_incorrect||0)} newly incorrect complete predictions</b>.</p>
            <p class="small-print">A regression loses a previously exact word; a newly incorrect prediction may have been UNCOVERED before. These are different risks.</p></div>
            <details class="impact-optional"><summary>Partial reach diagnostics (not accuracy)</summary><p>+${fmt(r.partial_char_gain||0)} reachable-prefix characters · −${fmt(r.partial_char_loss||0)} lost; +${fmt(r.potential_match_gain||0)} locally matchable characters.</p></details>
            <h4>Affected GOLD words <small>(highest risk first; up to 30)</small></h4>
            <div class="impact-examples-scroll"><table class="impact-examples"><thead><tr><th>Word</th><th>GOLD</th><th>Before</th><th>With rule</th><th>Impact</th></tr></thead><tbody>${examples||'<tr><td colspan="5">No affected words.</td></tr>'}</tbody></table></div>
            <p class="small-print">Simulation only. No files were changed. Results are measured on saved GOLD.</p></section>`;
        }else{
          $('dialogImpact').innerHTML=`<div class="impact danger-text"><b>Validation failed.</b> ${escape(r.diagnostics?.[0]?.message||r.message)}</div>`;
        }
      } catch(err){toast(err.message,true);}
    };
    // An existing instruction may be edited to add a distinct context. Check
    // current saved Rulipop, but never alter the editor or its selection.
    let existingInstructions=null;
    const canonicalInstruction=s=>s.split('#',1)[0].replace(/\s*->\s*/g,' -> ').trim().replace(/\s+/g,' ');
    const updateProposalAvailability=()=>{
      if(!existingInstructions)return;
      const instruction=$('proposalText')?.value.trim()||'';
      const repeated=existingInstructions.has(canonicalInstruction(instruction));
      $('dialogAccept').disabled=!instruction||repeated;
      $('dialogImpact').textContent=repeated
        ? 'This instruction is already in your Rulipop file. Edit its context or select another EM mapping.'
        : 'Preview is optional. '+copyLabel+' validates the instruction without changing your project.';
    };
    $('proposalText').addEventListener('input',updateProposalAvailability);
    api('/api/file/rules').then(file=>{
      if(state.dialog!==activeRuleDialog||!$('proposalText'))return;
      existingInstructions=new Set(file.content.split('\n')
        .filter(line=>line.includes('->')&&!line.trimStart().startsWith('#'))
        .map(canonicalInstruction));
      updateProposalAvailability();
    }).catch(err=>toast('Unable to check existing rules: '+err.message,true));
    $('dialogAccept').onclick=async()=>{
      if(state.dirty){toast('Save your current editor changes before copying a validated instruction.',true);return;}
      const instruction=$('proposalText').value.trim();
      if(!instruction){toast('Enter a Rulipop instruction.',true);return;}
      $('dialogAccept').disabled=true;
      try{
        const check=await api('/api/rule/validate',{method:'POST',body:JSON.stringify({instruction})});
        if(state.dialog!==activeRuleDialog)return;
        if(!check.valid){
          $('dialogImpact').textContent=check.diagnostics?.[0]?.message||check.message||'Invalid Rulipop instruction.';
          $('dialogAccept').disabled=false;
          return;
        }
        await copyBriefText(instruction);
        if(state.dialog!==activeRuleDialog)return;
        closeDialog();
        // Keep EM Mappings, the selection, scroll position and open editor.
        // Copying neither writes rules nor runs evaluation or retrains EM.
        toast('Rulipop instruction copied. Paste it where you want in G2P_Rules.rlp.');
      }catch(err){
        if(state.dialog!==activeRuleDialog)return;
        toast('Could not copy the rule: '+readableError(err.message),true);
        $('dialogAccept').disabled=false;
      }
    };
  }
  async function openBatchExceptionDialog(){
    if(state.assistantLock)return;
    if(!state.selectedExceptionWords.size)return;
    if(state.resultOutdated||(state.corpusValidation&&!state.corpusValidation.valid)){toast('Validate the corpus and reevaluate rules before proposing lexical exceptions.',true);return;}
    if(!(await ensureSaved()))return;
    if(state.resultOutdated){toast('Evaluate Rules to refresh changed GOLD data before continuing.',true);return;}
    const words=[...state.selectedExceptionWords];
    try{
      const reply=await api('/api/exceptions/batch/preview',{method:'POST',body:JSON.stringify({words})});
      state.dialog={type:'exceptionBatch',words,entries:reply.entries,corpusSha:reply.corpus_sha};
      const currentDialog=state.dialog;
      // The server has already validated every GOLD entry in the preview.
      // Sorting is an explicit presentation choice, and the accepted order must
      // match the order the linguist sees. Existing lexicon entries are untouched.
      const renderExceptionPreview=()=>{
        const list=reply.entries.map(info=>`<tr><td>${escape(info.word)}</td><td>${escape(info.gold)}</td><td>${escape(info.line)}</td></tr>`).join('');
        $('exceptionBatchRows').innerHTML=list;
      };
      commonDialog('Add GOLD lexical exceptions',
        'Review the selected words and their verified GOLD transcriptions. The whole batch is saved together; nothing is overwritten.',
        `<div class="proposal-sort-row"><button id="sortExceptionsAZ" type="button" class="mini-btn">Sort exceptions A–Z</button></div><div class="batch-exception-preview"><table class="data-table"><thead><tr><th>Word</th><th>GOLD transcription</th><th>Corpus line</th></tr></thead><tbody id="exceptionBatchRows"></tbody></table></div><div class="small-print">${reply.count} new lexical exceptions. No files changed yet. Existing entries and conflicting versions are rejected.</div>`);
      renderExceptionPreview();
      $('sortExceptionsAZ').addEventListener('click',()=>{
        reply.entries.sort((a,b)=>a.word.localeCompare(b.word,'en',{sensitivity:'base'}));
        words.splice(0,words.length,...reply.entries.map(info=>info.word));
        renderExceptionPreview();
      });
      $('dialogPreview').style.display='none';
      $('dialogAccept').textContent=`Add ${reply.count} exceptions`;
      $('dialogAccept').disabled=false;
      $('dialogAccept').onclick=async()=>{
        if(!(await ensureSaved()))return;
        $('dialogAccept').disabled=true;
        try{
          const lex=await api('/api/file/exceptions');
          const accepted=await api('/api/exceptions/batch/accept',{method:'POST',body:JSON.stringify({words,expected_sha:lex.sha,expected_corpus_sha:reply.corpus_sha})});
          if(state.dialog!==currentDialog)return;
          closeDialog();state.selectedExceptionWords.clear();applyResult(accepted.result);
          if(state.activeFile==='exceptions'){state.activeFile=null;await openFile('exceptions');}
          toast(`${accepted.added} GOLD lexical exceptions added.`);
        }catch(err){toast(err.message,true);$('dialogAccept').disabled=false;}
      };
    }catch(err){toast(err.message,true);}
  }

  async function openExceptionDialog(word){
    if(state.assistantLock)return;
    if(state.corpusValidation&&!state.corpusValidation.valid){toast('Correct corpus errors and validate again before adding GOLD exceptions.',true);return;}
    if(!(await ensureSaved()))return;
    try{
      const info=await api('/api/exception/preview',{method:'POST',body:JSON.stringify({word})});
      state.dialog={type:'exception',info};
      commonDialog('Add to lexical exceptions',
        'The GOLD transcription will be copied exactly from your corpus. Exceptions override the general mapping rules.',
        `<div class="overline">Corpus line ${info.line}</div><div class="code-line">${escape(info.entry)}</div><div class="impact">Source: verified GOLD corpus. Existing exceptions and phoneme inventory will be checked before saving.</div>`);
      $('dialogPreview').style.display='none';
      $('dialogAccept').textContent='Add exception';
      $('dialogAccept').disabled=false;
      $('dialogAccept').onclick=async()=>{
        $('dialogAccept').disabled=true;
        try {
          const lex=await api('/api/file/exceptions');
          const reply=await api('/api/exception/accept',{method:'POST',body:JSON.stringify({word,expected_sha:lex.sha})});
          closeDialog();applyResult(reply.result);toast(word+' added to lexical exceptions.');
          if(state.activeFile==='exceptions'){state.activeFile=null;await openFile('exceptions');}
        }catch(err){toast(err.message,true);$('dialogAccept').disabled=false;}
      };
    }catch(err){toast(err.message,true);}
  }

  // Three-pane layout: pointer + keyboard accessible resizing, restored per browser.
  // This affects only presentation, never project files or corpus data.
  function setupResizablePanels() {
    const layout = $('panesLayout');
    const leftHandle = $('splitterLeft'), rightHandle = $('splitterRight');
    if (!layout || !leftHandle || !rightHandle) return;
    const storageKey = 'SweetG2P.preview.panelWidths.v1';
    const defaults = {left: 236, right: 440};
    const widths = {...defaults};
    const collapsed = {left:false,right:false};
    try {
      const old = JSON.parse(window.localStorage.getItem(storageKey) || 'null');
      if (old && Number.isFinite(old.left) && Number.isFinite(old.right)) {
        widths.left = old.left; widths.right = old.right;
        collapsed.left = old.collapsedLeft === true; collapsed.right = old.collapsedRight === true;
      }
    } catch (_) { /* Optional browser preference: storage may be disabled. */ }
    const minLeft = 170, maxLeft = 450, minRight = 280, maxRight = 850;
    const minMiddle = 270, handleTotal = 18;
    function normalize() {
      const available = Math.max(0, layout.clientWidth - minMiddle - handleTotal);
      const minL = collapsed.left ? 0 : minLeft;
      const minR = collapsed.right ? 0 : minRight;
      widths.left = Math.max(minLeft, Math.min(maxLeft, widths.left));
      widths.right = Math.max(minRight, Math.min(maxRight, widths.right));
      let actualL = collapsed.left ? 0 : widths.left;
      let actualR = collapsed.right ? 0 : widths.right;
      if (actualL + actualR > available) {
        actualR = Math.max(minR, available - actualL);
      }
      if (actualL + actualR > available) {
        actualL = Math.max(minL, available - actualR);
      }
      layout.style.setProperty('--left-width', Math.max(0, actualL) + 'px');
      layout.style.setProperty('--right-width', Math.max(0, actualR) + 'px');
      layout.classList.toggle('left-collapsed', collapsed.left);
      layout.classList.toggle('right-collapsed', collapsed.right);
      leftHandle.setAttribute('aria-valuenow', String(Math.round(Math.max(0, actualL))));
      rightHandle.setAttribute('aria-valuenow', String(Math.round(Math.max(0, actualR))));
      $('toggleLeftPane').textContent = collapsed.left ? '›' : '‹';
      $('toggleLeftPane').setAttribute('aria-label', collapsed.left ? 'Show project files' : 'Hide project files');
      $('toggleLeftPane').title = collapsed.left ? 'Show project files' : 'Hide project files';
      $('toggleLeftPane').setAttribute('aria-expanded', String(!collapsed.left));
      $('toggleRightPane').textContent = collapsed.right ? '‹' : '›';
      $('toggleRightPane').setAttribute('aria-label', collapsed.right ? 'Show results' : 'Hide results');
      $('toggleRightPane').title = collapsed.right ? 'Show results' : 'Hide results';
      $('toggleRightPane').setAttribute('aria-expanded', String(!collapsed.right));
    }
    function update(side, proposed) {
      collapsed[side] = false;
      const available = Math.max(0, layout.clientWidth - minMiddle - handleTotal);
      const other = side === 'left' ? (collapsed.right ? 0 : widths.right) : (collapsed.left ? 0 : widths.left);
      const low = side === 'left' ? minLeft : minRight;
      const high = side === 'left' ? maxLeft : maxRight;
      widths[side] = Math.max(low, Math.min(high, available - other, proposed));
      normalize();
    }
    function persist() {
      try { window.localStorage.setItem(storageKey, JSON.stringify({...widths,
        collapsedLeft:collapsed.left, collapsedRight:collapsed.right})); }
      catch (_) { /* nonessential */ }
    }
    function toggle(side) {
      collapsed[side] = !collapsed[side];
      normalize(); persist();
    }
    $('toggleLeftPane').addEventListener('pointerdown', e => e.stopPropagation());
    $('toggleRightPane').addEventListener('pointerdown', e => e.stopPropagation());
    $('toggleLeftPane').addEventListener('click', () => toggle('left'));
    $('toggleRightPane').addEventListener('click', () => toggle('right'));
    function wire(handle, side) {
      handle.addEventListener('pointerdown', event => {
        if (event.button !== 0) return;
        event.preventDefault();
        const originX = event.clientX;
        const origin = widths[side];
        handle.setPointerCapture(event.pointerId);
        layout.classList.add('resizing'); handle.classList.add('active');
        function move(e) {
          if (e.pointerId !== event.pointerId) return;
          const dx = e.clientX - originX;
          update(side, origin + (side === 'left' ? dx : -dx));
        }
        function stop(e) {
          if (e.pointerId !== event.pointerId) return;
          handle.removeEventListener('pointermove', move);
          handle.removeEventListener('pointerup', stop);
          handle.removeEventListener('pointercancel', stop);
          layout.classList.remove('resizing'); handle.classList.remove('active');
          if (handle.hasPointerCapture(e.pointerId)) handle.releasePointerCapture(e.pointerId);
          persist();
        }
        handle.addEventListener('pointermove', move);
        handle.addEventListener('pointerup', stop);
        handle.addEventListener('pointercancel', stop);
      });
      handle.addEventListener('keydown', event => {
        if (!['ArrowLeft','ArrowRight','Home','End'].includes(event.key)) return;
        event.preventDefault();
        const step = event.shiftKey ? 50 : 16;
        const sign = side === 'left' ? 1 : -1;
        if (event.key === 'Home') update(side, side === 'left' ? minLeft : minRight);
        else if (event.key === 'End') update(side, side === 'left' ? maxLeft : maxRight);
        else update(side, widths[side] + sign * (event.key === 'ArrowRight' ? step : -step));
        persist();
      });
      handle.addEventListener('dblclick', event => { if(event.target.closest('.pane-collapse-btn'))return; collapsed[side]=false; update(side, defaults[side]); persist(); });
    }
    wire(leftHandle, 'left'); wire(rightHandle, 'right');
    window.addEventListener('resize', normalize);
    normalize();
  }

  // Local project/file actions. Only localhost uses these endpoints.
  // Only one top-level File/Edit/View/Help menu can be open at any time.
  // `except` preserves the menu the user is about to open or already opened.
  function closeMenus(except=null){
    document.querySelectorAll('.app-menu[open]').forEach(el=>{if(el!==except)el.open=false;});
  }
  function resetUndo(){state.undoStack=[$('sourceText').value];state.undoIndex=0;}
  function rememberUndo(){
    if(state.undoInProgress||state.activeFile===null||state.config)return;
    const v=$('sourceText').value;
    if(state.undoStack[state.undoIndex]===v)return;
    state.undoStack=state.undoStack.slice(0,state.undoIndex+1);
    state.undoStack.push(v);if(state.undoStack.length>120)state.undoStack.shift();
    state.undoIndex=state.undoStack.length-1;
  }
  function historyEdit(delta){
    if(state.assistantLock)return;
    if(state.config||state.undoIndex+delta<0||state.undoIndex+delta>=state.undoStack.length)return;
    const before=$('sourceText').value;
    state.undoIndex+=delta;state.undoInProgress=true;$('sourceText').value=state.undoStack[state.undoIndex];
    state.undoInProgress=false;updateLineNumbers();setDirty(state.file?.content!==$('sourceText').value);if(!$('findBar').hidden)computeFindMatches();
    $('sourceText').focus();
    if(state.activeFile==='rules'){
      const a=before.split('\n'),b=$('sourceText').value.split('\n');let first=0,tail=0;
      while(first<Math.min(a.length,b.length)&&a[first]===b[first])first++;
      while(tail<Math.min(a.length,b.length)-first&&a[a.length-1-tail]===b[b.length-1-tail])tail++;
      let line=first;while(line<b.length-tail&&(!b[line].trim()||b[line].trimStart().startsWith('#')))line++;
      selectSourceLine(Math.min(b.length,(line<b.length-tail?line:first)+1));
    }
  }
  async function reloadProject(runEvaluation=false){
    clearTimeout(state.uiPositionTimer);state.uiPositionTimer=null;
    state.keyboardRequestId++;state.keyboardInventory=null;state.keyboardOpen=false;state.keyboardLoading=false;
    const data=await api('/api/bootstrap');
    const previousProjectPath=state.projectPath;
    state.restoring=true;
    try {
      window.SweetResearchNotes.projectChanged(data.project_cfg);
      closeCollectionBrief();
      state.projectPath=data.project_cfg;state.projectEntry=data.project_entry;state.emptySymbol=data.empty_symbol||'∅';
      state.assistantProjectKey=data.partitions?.present?data.project_cfg+'::partition:'+(data.partitions.id||'invalid'):null;
      $('openGeneralization').hidden=!data.partitions?.present;
      state.refinementProjectChanged?.((state.assistantProjectKey||state.projectPath));state.maintenanceProjectChanged?.((state.assistantProjectKey||state.projectPath));state.lexicalProjectChanged?.((state.assistantProjectKey||state.projectPath));
      state.temporary=!!data.temporary;state.temporaryEdited=state.temporary&&!!data.partitions?.present;
      $('projectName').textContent=data.project;
      $('projectInfo').textContent=data.language+(state.temporary?' · Temporary workspace — Save Project As to keep':' · Project workspace');
      $('projectPath').textContent=data.base;$('projectPath').title=data.base;
      state.activeFile=null;state.file=null;state.config=null;state.configDraft=null;state.emConfigHistory=null;
      setDirty(false); // Closing with discarded edits must not save them into the new project.
      closeAdvancedCoverage();
      state.advancedCoveragePreview=null;state.advancedCoverageBusy=false;
      $('advancedCoverageForm').reset();delete $('advancedCoverageForm').dataset.initialized;
      $('advancedCoverageResult').textContent='Choose your conditions, then select Check GOLD coverage.';
      pendingSemanticUpdates.requests=false;pendingSemanticUpdates.evaluation=false;++semanticGeneration;clearTimeout(semanticUpdateTimer);semanticUpdateTimer=null;
      state.result=null;state.evaluatingRules=false;state.evaluationFailed=false;updateGlobalRuleProgress();state.corpusAnalysis=null;invalidateRuleEvidence();state.ruleEvidence=null;state.ruleEvidenceError='';state.ruleEvidenceOutdated=false;state.ruleEvidenceLoading=false;++state.ruleEvidenceLoadToken;state.corpusValidation=null;++state.quickCoverageToken;cancelQuickCoverageSearchTimer();state.quickCoverageBusy=false;state.quickCoveragePreview=null;state.quickCoverageDraft={sequence:"",position:"ANYWHERE",min_words:3};state.ruleEvidencePage=1;state.ruleEvidenceScrollTop=0;state.ruleEvidenceSpelling=null;state.ruleEvidenceQueryToken++;state.requestsSecondaryExpanded=false;
      state.mappings=[];state.mappingAvailable=false;state.selectedMappings.clear();state.selectedExceptionWords.clear();state.wordVisibleLimit=650;
      // 066AP: a different project starts with unrestricted filters and probability sorting.
      clearTimeout(mappingDebounce);
      ++mappingRequestToken;
      if(previousProjectPath!==data.project_cfg){
        Object.assign(state,{mappingSearch:'',mappingScope:'either',mappingOperation:'',
          mappingProbOperator:'gte',mappingProbThreshold:'',mappingMinExpected:'',
          mappingExcludeExisting:false,mappingSortMode:'expected',mappingOffset:0});
      }
      state.mappingDraftFilters=null;
      showFileTree(data.file_tree);await restoreProject(data);
    }finally{state.restoring=false;}
  }
  async function renameFile(key){
    if(state.assistantLock)return;
    closeMenus();
    if(key==='project_cfg'){toast('Project.cfg has a fixed filename. Use File → Save Project As to rename a project.',true);return;}
    if(!(await ensureSaved()))return;
    const item=[...document.querySelectorAll('.tree-item')].find(b=>b.dataset.file===key);
    if(!item){toast('Select a file from the left panel first.',true);return;}
    // Inline editor: no browser prompt, no implicit rename on blur.
    document.querySelectorAll('.tree-inline-rename').forEach(row=>row.querySelector('[data-inline-cancel]')?.click());
    try{
      const data=await api('/api/file/'+encodeURIComponent(key));
      const row=document.createElement('div');row.className='tree-inline-rename';
      const input=document.createElement('input');input.type='text';input.className='tree-inline-input';
      input.value=data.name;input.setAttribute('aria-label',`New name for ${data.name}`);
      const accept=document.createElement('button');accept.type='button';accept.textContent='✓';accept.title='Save new filename';accept.setAttribute('aria-label','Save new filename');
      const cancel=document.createElement('button');cancel.type='button';cancel.textContent='×';cancel.title='Cancel rename';cancel.setAttribute('aria-label','Cancel rename');
      row.append(input,accept,cancel);item.hidden=true;item.after(row);
      const discard=()=>{row.remove();item.hidden=false;};
      cancel.dataset.inlineCancel='true';cancel.addEventListener('click',discard);
      const submit=async()=>{
        const proposed=input.value.trim();
        if(!proposed){toast('Filename cannot be empty.',true);input.focus();return;}
        if(proposed===data.name){discard();return;}
        accept.disabled=true;cancel.disabled=true;
        try{
          await api('/api/file/'+encodeURIComponent(key)+'/rename',{method:'POST',body:JSON.stringify({new_name:proposed,expected_sha:data.sha})});
          discard();await reloadProject();if(key!=='rules')await openFile(key);
          toast('Renamed '+data.name+' → '+proposed+'. Project.cfg references were updated.');
        }catch(err){toast('Rename failed: '+err.message,true);accept.disabled=false;cancel.disabled=false;input.focus();}
      };
      accept.addEventListener('click',submit);
      input.addEventListener('keydown',e=>{e.stopPropagation();if(e.key==='Enter'){e.preventDefault();submit();}if(e.key==='Escape'){e.preventDefault();discard();}});
      input.focus();const dot=data.name.lastIndexOf('.');input.setSelectionRange(0,dot>0?dot:data.name.length);
    }catch(err){toast('Cannot rename file: '+err.message,true);}
  }
  async function switchProject(path, importFiles=false){
    if(state.assistantLock)return;
    if(state.temporary && state.temporaryEdited && !window.confirm('This temporary workspace has changes that will be discarded after the session. Use File → Save Project As first to keep them. Open another project anyway?'))return false;
    if(!(await ensureSaved()))return false;
    if(!(await window.SweetResearchNotes.beforeProjectChange())){toast('Save Notes.txt before switching projects.',true);return false;}
    await flushWorkspaceUI();
    const data=await api(importFiles?'/api/project/import-files':'/api/project/open',{method:'POST',body:JSON.stringify({project_cfg:path})});
    await reloadProject();toast((importFiles?'Imported project configuration: ':'Opened project: ')+data.project);
    return true;
  }
  async function closeCurrentProject(){
    if(state.assistantLock)return;
    closeMenus();
    if(state.busy || projectBrowser.loading){
      toast('Finish the current operation before closing the project.',true);return false;
    }
    // Closing must never silently save a draft into the existing project.
    if(state.dirty && !window.confirm('The current file has unsaved changes. Close the project and discard these edits?'))return false;
    if(state.temporary && state.temporaryEdited && !window.confirm('This temporary workspace has changes that will be lost. Use File → Save Project As to keep them. Close anyway?'))return false;
    try{
      if(!(await window.SweetResearchNotes.beforeProjectChange())){toast('Save Notes.txt before closing the project.',true);return false;}
      await flushWorkspaceUI();
      await api('/api/project/close',{method:'POST'});
      await reloadProject(false);
      // The scratch project is disposable, but the program and browser remain open.
      state.temporary=true;state.temporaryEdited=false;
      switchTab('words');
      toast('Project closed. Open, import or create a project to continue.');
      return true;
    }catch(err){toast('Cannot close project: '+err.message,true);return false;}
  }
  // Project manager: real Ubuntu/GTK file chooser, with a typed-path fallback.
  // No in-browser directory traversal and no browser-provided fake paths.
  const projectBrowser = {mode:null,loading:false};
  function normalizedProjectName(raw){
    let name=String(raw||'').trim();
    while(/\.sgp$/i.test(name))name=name.slice(0,-4).trimEnd();
    return name;
  }
  function projectBrowserValidFolderName(raw){
    const name=normalizedProjectName(raw);
    return !!name && name!=='.' && name!=='..' && !name.startsWith('.') &&
      !/[/\\<>:\"|?*\x00-\x1f\x7f]/.test(name) && !/[. ]$/.test(name);
  }
  function updateProjectBrowserConfirm(){
    const mode=projectBrowser.mode;
    const path=$('projectBrowserPath').value.trim();
    const name=$('projectBrowserProjectName').value.trim();
    const isFile=(mode==='open'||mode==='import-files');
    const fileValid=mode==='open'?/\.sgp$/i.test(path):path.endsWith('/Project.cfg')||/\.zip$/i.test(path);
    $('projectBrowserConfirm').disabled=projectBrowser.loading || !path ||
      (isFile?!fileValid:!projectBrowserValidFolderName(name));
    $('projectBrowserBrowse').disabled=projectBrowser.loading || mode==='rename-project';
  }
  function closeProjectBrowser(){
    if(projectBrowser.loading)return;
    $('projectBrowserOverlay').hidden=true;
    projectBrowser.mode=null;
  }
  async function browseNativeProjectPath(){
    if(!projectBrowser.mode || projectBrowser.loading || projectBrowser.mode==='rename-project')return;
    const mode=projectBrowser.mode==='open'?'open':projectBrowser.mode==='import-files'?'import':'directory';
    projectBrowser.loading=true;updateProjectBrowserConfirm();
    // The native GTK chooser must be the ONLY visible dialog while selecting.
    // Keep the manual-path form hidden unless Zenity is unavailable or a
    // selected .sgp or imported project files cannot be opened.
    $('projectBrowserOverlay').hidden=true;
    $('projectBrowserStatus').textContent='Opening the system file picker…';
    try{
      const result=await api('/api/dialog/select',{method:'POST',body:JSON.stringify({
        mode,initial_path:$('projectBrowserPath').value.trim()||null
      })});
      if(!result.path){
        if(mode!=='directory')projectBrowser.mode=null; // Cancel means cancel file selection.
        else{
          $('projectBrowserStatus').textContent='Selection cancelled. Enter a parent directory or choose Browse again.';
          $('projectBrowserOverlay').hidden=false;
        }
        return;
      }
      $('projectBrowserPath').value=result.path;
      if(mode!=='directory'){
        // On success no intermediate SweetG2P window is ever displayed.
        // If the current user declines to switch, just leave it unchanged.
        await switchProject(result.path,mode==='import');
        projectBrowser.mode=null;
      }else{
        $('projectBrowserStatus').textContent='Parent directory selected. Enter the new folder name.';
        $('projectBrowserOverlay').hidden=false;
      }
    }catch(err){
      // Actual failures (missing Zenity, unreadable cfg, etc.) preserve the
      // useful manually editable path as a fallback instead of trapping user.
      $('projectBrowserStatus').textContent=err.message;
      $('projectBrowserOverlay').hidden=false;
      $('projectBrowserPath').focus();
    }finally{projectBrowser.loading=false;updateProjectBrowserConfirm();}
  }
  async function openProjectBrowser(mode){
    if(state.assistantLock)return;
    if(state.busy || projectBrowser.loading){toast('Wait for the current operation to finish.',true);return;}
    if(mode==='rename-project'&&(state.temporary||!state.projectEntry)){toast('Save the project as a portable .sgp first.',true);return;}
    projectBrowser.mode=mode;projectBrowser.loading=false;
    $('projectBrowserPath').readOnly=mode==='rename-project';
    $('projectBrowserTitle').textContent=mode==='open'?'Open SweetG2P project':mode==='import-files'?'Import Project Configuration':mode==='new'?'Create new project':mode==='rename-project'?'Rename Project':'Save Project As';
    $('projectBrowserConfirm').textContent=mode==='open'?'Open project':mode==='import-files'?'Import files':mode==='new'?'Create project':mode==='rename-project'?'Rename project':'Save project copy';
    $('projectBrowserCreateFields').hidden=(mode==='open'||mode==='import-files');
    $('projectBrowserLanguageLabel').hidden=mode!=='new';
    $('projectBrowserPathLabel').textContent=mode==='open'?'.sgp file (complete path)':mode==='import-files'?'Project.cfg or .zip (complete path)':'Parent directory (complete path)';
    $('projectBrowserPath').placeholder=mode==='open'?'/path/to/My_Project/My_Project.sgp':mode==='import-files'?'/path/to/project/Project.cfg or /path/to/project.zip':'/path/to/parent/directory';
    $('projectBrowserProjectName').value=mode==='new'?'New_G2P_Project':mode==='rename-project'?normalizedProjectName($('projectName').textContent):'Copy_of_'+normalizedProjectName($('projectName').textContent);
    $('projectBrowserLanguage').value='';
    const cfg=(state.projectPath||'').replace(/\\/g,'/');
    const projectDir=cfg.endsWith('/project/Project.cfg')?cfg.slice(0,-'/project/Project.cfg'.length):cfg.slice(0,cfg.lastIndexOf('/'));
    const parent=projectDir.slice(0,projectDir.lastIndexOf('/'))||'/';
    const temporary=cfg.includes('/sweetg2p-session-');
    const entry=(state.projectEntry||'').replace(/\\/g,'/');
    $('projectBrowserPath').value=mode==='open'?(temporary?'':(entry||projectDir)):
      mode==='import-files'?(temporary?'':cfg):(temporary?'':parent);
    $('projectBrowserStatus').textContent=mode==='open'?'Choose a .sgp project file, or paste its absolute path.':
      mode==='import-files'?'Choose Project.cfg from an extracted project, or choose a .zip package. Project.cfg imports add a .sgp entry; ZIP imports create a new project in ~/SweetG2P_Projects without overwriting files.':
      (mode==='rename-project'?'Rename the current project in its existing parent directory. All project files and history are retained. Existing folders are never overwritten.':mode==='save-as'?'Choose a parent directory and one project name. The copy preserves inputs, EM models, reports, logs, and history. No existing folder is overwritten.':
      'Choose a parent directory (or type its path), then enter one project name (extension optional).');
    // Open Project shows only the Ubuntu chooser. The local form appears only
    // as a fallback when opening the chooser or selected project fails.
    $('projectBrowserOverlay').hidden=(mode==='open'||mode==='import-files');
    updateProjectBrowserConfirm();
    if(mode==='open'||mode==='import-files')await browseNativeProjectPath();
    else if(mode==='rename-project'){$('projectBrowserProjectName').focus();$('projectBrowserProjectName').select();}
    else $('projectBrowserPath').focus();
  }
  async function confirmProjectBrowser(){
    if(state.assistantLock)return;
    if(projectBrowser.loading||!projectBrowser.mode)return;
    const mode=projectBrowser.mode;
    const path=$('projectBrowserPath').value.trim();
    const name=normalizedProjectName($('projectBrowserProjectName').value);
    if(!path){toast('Enter a full local path.',true);return;}
    if(mode==='open'&&!/\.sgp$/i.test(path)){toast('Select a .sgp project file.',true);return;}
    if(mode==='import-files'&&!(path.endsWith('/Project.cfg')||/\.zip$/i.test(path))){toast('Select Project.cfg or a .zip package.',true);return;}
    if(mode!=='open'&&mode!=='import-files'&&!projectBrowserValidFolderName(name)){toast('Enter a valid project name.',true);return;}
    projectBrowser.loading=true;updateProjectBrowserConfirm();
    try{
      if(mode==='open'||mode==='import-files'){
        if(!(await switchProject(path,mode==='import-files')))return;
      }else{
        if(!(await ensureSaved()))return;
        if(!(await window.SweetResearchNotes.beforeProjectChange())){toast('Save Notes.txt before creating or copying projects.',true);return;}
        if(mode==='rename-project'){
          await flushWorkspaceUI();
          const result=await api('/api/project/rename',{method:'POST',body:JSON.stringify({name,expected_project:state.projectPath})});
          await reloadProject();
          toast('Renamed project: '+result.project);
        }else{
        const language=mode==='new'?$('projectBrowserLanguage').value.trim():'';
        const result=await api('/api/project/'+(mode==='new'?'new':'save-as'),{
          method:'POST',body:JSON.stringify({parent_directory:path,name,language})
        });
        await reloadProject(mode!=='new');
        toast('Created project: '+result.project);
        }
      }
      $('projectBrowserOverlay').hidden=true;
      projectBrowser.mode=null;
    }catch(err){toast('Project operation failed: '+err.message,true);$('projectBrowserStatus').textContent=err.message;}
    finally{projectBrowser.loading=false;updateProjectBrowserConfirm();}
  }
  function setupProjectBrowser(){
    $('projectBrowserClose').addEventListener('click',closeProjectBrowser);
    $('projectBrowserCancel').addEventListener('click',closeProjectBrowser);
    $('projectBrowserBrowse').addEventListener('click',browseNativeProjectPath);
    $('projectBrowserConfirm').addEventListener('click',confirmProjectBrowser);
    $('projectBrowserOverlay').addEventListener('click',e=>{if(e.target===$('projectBrowserOverlay'))closeProjectBrowser();});
    for(const id of ['projectBrowserPath','projectBrowserProjectName','projectBrowserLanguage']){
      $(id).addEventListener('input',updateProjectBrowserConfirm);
      $(id).addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();confirmProjectBrowser();}});
    }
    $('projectBrowserOverlay').addEventListener('keydown',e=>{if(e.key==='Escape'){e.preventDefault();e.stopPropagation();closeProjectBrowser();}});
  }
  async function projectAction(action){
    if(state.assistantLock)return;
    closeMenus();
    if(action==='open'||action==='import-files'||action==='new'||action==='save-as'||action==='rename-project')return openProjectBrowser(action);
    if(action==='download'||action==='download-full'){
      try{
        if(!(await ensureSaved()))return;
        if(!(await window.SweetResearchNotes.flush())){toast('Save Notes.txt before exporting the project.',true);return;}
        if(action==='download-full')await downloadZip('/api/project/download-full');
        else await downloadZip('/api/project/export-configuration');
      }catch(err){toast('Project operation failed: '+err.message,true);}
    }
  }
  async function downloadZip(endpoint){
    const response=await fetch(endpoint,{method:'POST'});
    if(!response.ok){let d={};try{d=await response.json();}catch(_){}throw new Error(d.detail||`Download failed (${response.status})`);}
    const blob=await response.blob();
    const header=response.headers.get('Content-Disposition')||'';
    const utf8Name=header.match(/filename\*=UTF-8''([^;]+)/i)?.[1];
    let filename='SweetG2P_export.zip';
    if(utf8Name){try{filename=decodeURIComponent(utf8Name);}catch(_){filename='SweetG2P_export.zip';}}
    else filename=header.match(/filename="?([^";]+)"?/i)?.[1]||filename;
    const url=URL.createObjectURL(blob);
    const anchor=document.createElement('a');anchor.href=url;anchor.download=filename;
    document.body.appendChild(anchor);anchor.click();anchor.remove();
    setTimeout(()=>URL.revokeObjectURL(url),60000);
    toast('Download ready: '+filename);
  }
  async function exportG2P(){
    if(state.assistantLock)return;
    closeMenus();
    if(state.busy)return;
    if(!(await ensureSaved()))return;
    try{await downloadZip('/api/export/g2p');}
    catch(err){toast('Export blocked: '+err.message,true);}
  }
  // Find operates while its input retains focus. Textarea selections alone are
  // unreliable when a different input has focus, so draw persistent highlights
  // in a non-interactive overlay above the textarea.
  function decodedFindQuery(value){return value.replace(/\\([nt])/g,(_,ch)=>ch==='n'?'\n':'\t');}
  function computeFindMatches(){
    const mode=state.findReplaceOpen?$('replaceMode').value:'plain';
    state.findMatchSpans=window.SweetTextSearch?.matches($('sourceText').value,state.findQuery,state.activeFile,mode) || (decodedFindQuery(state.findQuery)?[...$('sourceText').value.matchAll(new RegExp(decodedFindQuery(state.findQuery).replace(/[.*+?^${}()|[\]\\]/g,'\\$&'),'giu'))].map(m=>({start:m.index,end:m.index+m[0].length})):[]);
    state.findMatches=state.findMatchSpans.map(item=>item.start);
    if(!state.findMatches.length)state.findPosition=-1;
    else if(state.findPosition<0||state.findPosition>=state.findMatches.length)state.findPosition=0;
    updateFindCount();updateReplaceAvailability();
    renderFindHighlights();
  }
  function updateFindCount(){
    const count=$('findCount');if(!count)return;
    const total=state.findMatches.length;
    count.textContent=total?`${state.findPosition+1} of ${total}`:'0 matches';
    $('findPrevious').disabled=!total;
    $('findNext').disabled=!total;
  }
  function findPositionInfo(text,offset){
    const before=text.slice(0,offset),newline=before.lastIndexOf('\n');
    return {line:before.split('\n').length-1,prefix:before.slice(newline+1)};
  }
  function findMetrics(){
    const txt=$('sourceText'),style=getComputedStyle(txt);
    const canvas=document.createElement('canvas'),ctx=canvas.getContext('2d');
    ctx.font=style.font;
    const cell=ctx.measureText('M').width+(parseFloat(style.letterSpacing)||0);
    const padX=parseFloat(style.paddingLeft)||0,padY=parseFloat(style.paddingTop)||0;
    const nominalStep=parseFloat(style.lineHeight)||21;
    // A no-wrap textarea lays out each line on the browser's subpixel grid.
    // Multiplying the computed CSS line-height by thousands of lines can
    // drift by a whole row (especially at fractional zoom). When the text
    // overflows vertically, scrollHeight measures its actual rendered extent.
    // Dividing that extent across all logical lines bounds the rounding error
    // to about one pixel instead of accumulating it per line.
    const lineCount=txt.value.split('\n').length;
    const padBottom=parseFloat(style.paddingBottom)||0;
    const measuredStep=(txt.scrollHeight-padY-padBottom)/lineCount;
    const step=txt.scrollHeight>txt.clientHeight&&Math.abs(measuredStep-nominalStep)<1
      ?measuredStep:nominalStep;
    return {txt,cell,step,padX,padY};
  }
  function findPixelWidth(text,cell){
    let columns=0;
    for(const ch of text){columns+=ch==='\t'?(4-columns%4):1;}
    return columns*cell;
  }
  function scrollFindMatchIntoView(offset){
    const text=$('sourceText').value,info=findPositionInfo(text,offset),m=findMetrics();
    const top=m.padY+info.line*m.step;
    const x=m.padX+findPixelWidth(info.prefix,m.cell);
    if(top<m.txt.scrollTop+8)m.txt.scrollTop=Math.max(0,top-3*m.step);
    if(top+m.step>m.txt.scrollTop+m.txt.clientHeight-8)m.txt.scrollTop=Math.max(0,top-m.txt.clientHeight+3*m.step);
    if(x<m.txt.scrollLeft+8)m.txt.scrollLeft=Math.max(0,x-3*m.cell);
    if(x>m.txt.scrollLeft+m.txt.clientWidth-45)m.txt.scrollLeft=Math.max(0,x-m.txt.clientWidth+10*m.cell);
  }
  function renderFindHighlights(){
    const layer=$('findHighlights');if(!layer)return;
    layer.replaceChildren();
    const visible=!$('findBar').hidden&&state.findMatches.length>0;
    layer.classList.toggle('active',visible);
    if(!visible)return;
    const text=$('sourceText').value;
    const m=findMetrics(),minY=-m.step,maxY=m.txt.clientHeight+m.step;
    let drawn=0;
    for(let i=0;i<state.findMatches.length&&drawn<250;i++){
      let pos=state.findMatches[i],remaining=state.findMatchSpans[i].end-pos,part=0;
      while(remaining>0&&part<6){
        const info=findPositionInfo(text,pos);
        const y=m.txt.offsetTop+m.padY+info.line*m.step-m.txt.scrollTop;
        const nextNewline=text.indexOf('\n',pos);
        const chunkLength=Math.min(remaining,nextNewline<0?remaining:nextNewline-pos);
        if(y>maxY)break;
        if(y>=minY){
          const segment=text.slice(pos,pos+chunkLength);
          const x=m.txt.offsetLeft+m.padX+findPixelWidth(info.prefix,m.cell)-m.txt.scrollLeft;
          const width=Math.max(5,findPixelWidth(segment,m.cell));
          if(x+width>=m.txt.offsetLeft&&x<=m.txt.offsetLeft+m.txt.clientWidth){
            const mark=document.createElement('span');
            mark.className='find-highlight'+(i===state.findPosition?' current':'');
            mark.style.left=x+'px';mark.style.top=y+'px';mark.style.width=width+'px';mark.style.height=m.step+'px';
            layer.appendChild(mark);drawn++;
          }
        }
        if(remaining<=chunkLength)break;
        pos+=chunkLength+1;remaining-=chunkLength+1;part++;
      }
    }
  }
  function showFindMatch(index){
    if(!state.findMatches.length)return;
    state.findPosition=((index%state.findMatches.length)+state.findMatches.length)%state.findMatches.length;
    const offset=state.findMatches[state.findPosition];
    // Do not focus textarea: search box, counter and navigation remain usable.
    $('sourceText').setSelectionRange(offset,state.findMatchSpans[state.findPosition].end);
    scrollFindMatchIntoView(offset);
    updateFindCount();renderFindHighlights();
  }
  function moveFind(direction){
    if(!state.findMatches.length)return;
    showFindMatch(state.findPosition<0?0:state.findPosition+direction);
  }
  function closeFind(){
    if(!$('findBar'))return;
    $('findBar').hidden=true;state.findPosition=-1;state.findMatches=[];state.findMatchSpans=[];state.findReplaceOpen=false;$('findReplaceControls').hidden=true;
    updateFindCount();renderFindHighlights();
  }
  function findInEditor(replace=false){
    if(state.config){toast('Open a text file to use Search.');return;}
    if(goLineController?.visible())goLineController.close('cancel');
    state.findReplaceOpen=replace;
    $('findReplaceControls').hidden=!replace;
    // Plain text is ALWAYS the default for each Find and Replace invocation.
    $('replaceMode').value='plain';
    $('replaceMode').querySelector('option[value="phonemes"]').disabled=!window.SweetTextSearch?.supportsPhonemes(state.activeFile);
    $('replaceMode').title=window.SweetTextSearch?.supportsPhonemes(state.activeFile)?'Phoneme-aware replacement is optional.':'This file uses plain-text replacement.';
    const source=$('sourceText');
    const start=source.selectionStart,end=source.selectionEnd;
    if(end>start){
      // Match Gedit: prefill Find with the actual source selection, not a
      // previous query; encode control characters for the existing finder.
      const selected=source.value.slice(start,end);
      if(selected.length<=500 && !selected.includes('\0')){
        state.findQuery=selected.replace(/\t/g,'\\t').replace(/\n/g,'\\n');
        state.findPosition=-1;
      }
    }
    $('findBar').hidden=false;
    $('findQuery').value=state.findQuery;
    computeFindMatches();
    if(state.findMatches.length){
      const selectedIndex=state.findMatches.indexOf(start);
      showFindMatch(selectedIndex>=0?selectedIndex:state.findPosition);
    }
    $('findQuery').focus();$('findQuery').select();
  }
  let goLineController=null;
  function goToLineInEditor(){
    if(state.config){toast('Go to Line is available in text files.');return;}
    closeFind();goLineController?.open();
  }
  function selectedReplacementRanges(all){
    const ranges=state.findMatchSpans;
    if(!ranges.length)return [];
    if(all)return ranges;
    let pos=state.findPosition;
    if(pos<0||pos>=ranges.length)pos=0;
    return [ranges[pos]];
  }
  function performReplacement(ranges, textBefore, replacement){
    if(state.assistantLock)return;
    if(!ranges.length)return;
    // Do not apply a stale preview if the file changed while confirmation was open.
    if($('sourceText').value!==textBefore){toast('The file changed. Review the replacement again.',true);computeFindMatches();return;}
    const after=window.SweetTextSearch.replaceRanges(textBefore,ranges,replacement);
    const cursor=ranges[0].start+replacement.length;
    window.SweetTextSearch.replaceTextarea($('sourceText'),after,cursor);
    // A synthetic input event is used only as a fallback by the shared helper.
    updateLineNumbers();rememberUndo();setDirty(true);scheduleWorkspaceUI();
    state.findPosition=-1;computeFindMatches();
    if(state.findMatches.length)showFindMatch(Math.min(state.findMatches.length-1,0));
    $('findQuery').focus();
  }
  function replaceFromEditor(all){
    const ranges=selectedReplacementRanges(all);
    if(!ranges.length)return;
    const from=$('sourceText').value;
    const replacement=window.SweetTextSearch.decode($('replaceWith').value);
    if($('replaceMode').value==='phonemes' && state.activeFile==='phonemes' && (!replacement.trim() || /\s/.test(replacement))){
      toast('In Phonemes.phn, a replacement must be exactly one phoneme token.',true);return;
    }
    if(all){
      window.SweetTextSearch.confirmAll('Review Find and Replace',from,ranges,replacement,
        ()=>performReplacement(ranges,from,replacement));
    }else performReplacement(ranges,from,replacement);
  }
  function updateReplaceAvailability(){
    const ok=state.findReplaceOpen && state.findMatches.length>0;
    $('replaceOne').disabled=!ok;$('replaceAll').disabled=!ok;
  }
  function setupFind(){
    updateFindCount();
    $('findQuery').addEventListener('input',e=>{
      state.findQuery=e.target.value;state.findPosition=-1;
      computeFindMatches();
      if(state.findMatches.length)showFindMatch(0);
      // The search box retains focus while matches highlight and scroll.
    });
    $('findQuery').addEventListener('keydown',e=>{
      if(e.key==='Enter'){e.preventDefault();moveFind(e.shiftKey?-1:1);}
      if(e.key==='Escape'){e.preventDefault();e.stopPropagation();closeFind();$('sourceText').focus();}
    });
    $('findPrevious').addEventListener('click',()=>{moveFind(-1);$('findQuery').focus();});
    $('findNext').addEventListener('click',()=>{moveFind(1);$('findQuery').focus();});
    $('findClose').addEventListener('click',()=>{closeFind();$('sourceText').focus();});
    $('replaceMode').addEventListener('change',()=>{state.findPosition=-1;computeFindMatches();});
    $('replaceWith').addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();replaceFromEditor(false);}else if(e.key==='Escape'){e.preventDefault();e.stopPropagation();closeFind();$('sourceText').focus();}});
    $('replaceOne').addEventListener('click',()=>replaceFromEditor(false));
    $('replaceAll').addEventListener('click',()=>replaceFromEditor(true));
    goLineController=window.SweetTextSearch?.bindGoToLine({editor:$('sourceText'),bar:$('goLineBar'),input:$('goLineInput'),status:$('goLineStatus'),closeButton:$('goLineClose'),highlight:$('goLineHighlight')});
  }
  function openStandaloneGuide(){
    const dialog=$('standaloneGuideDialog');
    $('standaloneGuideCopyStatus').textContent='';
    if(!dialog.open)dialog.showModal();
    $('standaloneGuideText').focus();
  }
  function setupStandaloneGuide(){
    const dialog=$('standaloneGuideDialog');
    const commands=$('standaloneGuideText');
    function close(){if(dialog.open)dialog.close();}
    $('standaloneGuideClose').addEventListener('click',close);
    $('standaloneGuideDone').addEventListener('click',close);
    $('standaloneGuideSelect').addEventListener('click',()=>{commands.focus();commands.select();});
    $('standaloneGuideCopy').addEventListener('click',async()=>{
      try {
        if(navigator.clipboard?.writeText){await navigator.clipboard.writeText(commands.value);}
        else {commands.focus();commands.select();if(!document.execCommand('copy'))throw new Error('Copy not available');}
        $('standaloneGuideCopyStatus').textContent='Copied.';
      }catch(_){commands.focus();commands.select();$('standaloneGuideCopyStatus').textContent='Select and press Ctrl+C to copy.';}
    });
  }
  // 066AQ — Tools → Sort Lines. Pure sorting is delegated to SweetSortLines;
  // the actual edit uses the focused textarea's input/undo lifecycle.
  let sortLastEditor='source';
  let sortPending=null;
  // 066AS: persistent visual feedback for a real textarea selection while the
  // Tools dropdown or native <dialog> has focus. No text or selection changes.
  let sortSelectionPreview=null;
  let sortSelectionLayer=null;
  function clearSortSelectionPreview(){
    sortSelectionPreview=null;
    if(sortSelectionLayer)sortSelectionLayer.hidden=true;
  }
  function drawSortSelectionPreview(){
    const info=sortSelectionPreview;
    if(!info || !info.editor.isConnected)return;
    const editor=info.editor;
    if(info.end<=info.start){clearSortSelectionPreview();return;}
    const viewport=editor.getBoundingClientRect();
    if(!viewport.width || !viewport.height){
      if(sortSelectionLayer)sortSelectionLayer.hidden=true;
      return;
    }
    if(!sortSelectionLayer){
      sortSelectionLayer=document.createElement('div');
      sortSelectionLayer.className='sort-selection-preview';
      sortSelectionLayer.setAttribute('aria-hidden','true');
      document.body.appendChild(sortSelectionLayer);
    }
    const layer=sortSelectionLayer;
    layer.hidden=false;
    layer.style.left=viewport.left+'px';
    layer.style.top=viewport.top+'px';
    layer.style.width=viewport.width+'px';
    layer.style.height=viewport.height+'px';
    const style=getComputedStyle(editor);
    const step=parseFloat(style.lineHeight)||21;
    const pad=parseFloat(style.paddingTop)||0;
    const startLine=info.text.slice(0,info.start).split('\n').length-1;
    // End at the start of a new line selects the previous line only.
    const endLine=info.text.slice(0,info.end-1).split('\n').length-1;
    const first=Math.max(startLine,Math.floor((editor.scrollTop-pad)/step)-1);
    const last=Math.min(endLine,Math.ceil((editor.scrollTop+viewport.height-pad)/step)+1);
    const fragment=document.createDocumentFragment();
    for(let i=first;i<=last;i++){
      const line=document.createElement('div');
      line.className='sort-selection-preview-row';
      line.style.top=(pad+i*step-editor.scrollTop)+'px';
      line.style.height=step+'px';
      fragment.appendChild(line);
    }
    layer.replaceChildren(fragment);
  }
  function showSortSelectionPreview(target){
    if(!target || target.editor.selectionStart===target.editor.selectionEnd){
      clearSortSelectionPreview();return;
    }
    sortSelectionPreview={
      editor:target.editor,text:target.editor.value,
      start:target.editor.selectionStart,end:target.editor.selectionEnd
    };
    drawSortSelectionPreview();
  }
  function sortTarget(){
    const notes=$('rnEditor');
    const wrapper=notes?.closest('.rn-docked,.rn-fallback');
    const notesVisible=!!(wrapper && !wrapper.hidden && wrapper.getClientRects().length);
    const notesDocked=notesVisible && wrapper.classList.contains('rn-docked');
    if(notesVisible && (notesDocked || sortLastEditor==='notes')){
      return {editor:notes,kind:'notes',label:'Notes.txt'};
    }
    if(!state.config && state.activeFile && !$('editorView').hidden){
      return {editor:$('sourceText'),kind:state.activeFile,label:state.file?.name||state.activeFile};
    }
    // Notes is still usable if a configuration form is active.
    if(notesVisible)return {editor:notes,kind:'notes',label:'Notes.txt'};
    return null;
  }
  function sortCurrentPlan(mode){
    const current=sortPending;
    if(!current)return null;
    return window.SweetSortLines.createPlan(current.text,current.start,current.end,current.kind,mode);
  }
  function updateSortPreview(){
    const mode=document.querySelector('input[name="sortLinesMode"]:checked')?.value||'az';
    const plan=sortCurrentPlan(mode);
    const preview=$('sortLinesPreview');
    $('sortLinesApply').disabled=!plan?.ok || !plan.changed;
    if(!plan?.ok){preview.textContent=plan?.reason||'No lines can be sorted.';return;}
    const note=plan.anchors?` · ${plan.anchors} separator/comment line(s) remain fixed`:'';
    const sample=plan.preview.length?` · First: ${plan.preview.join(' / ')}`:'';
    preview.textContent=plan.changed
      ?`${plan.sortedLines} lines in ${plan.groups} block(s)${note}${sample}`
      :`The selected lines are already in this order (${plan.sortedLines} lines).`;
  }
  function closeSortLines(){
    const dialog=$('sortLinesDialog');
    const previous=sortPending;
    if(dialog.open)dialog.close();
    sortPending=null;
    clearSortSelectionPreview();
    // On Cancel, the original selection should be visible and editable again.
    if(previous?.editor.isConnected){
      previous.editor.focus({preventScroll:true});
      previous.editor.setSelectionRange(previous.start,previous.end);
    }
  }
  function openSortLines(){
    closeMenus();
    const target=sortTarget();
    if(!target){toast('Open an editable text file to use Sort Lines.',true);return;}
    const editor=target.editor;
    const text=editor.value;
    const start=editor.selectionStart,end=editor.selectionEnd;
    // Only Corpus.cps may be sorted wholesale without selecting text.
    if(start===end && target.kind!=='corpus'){
      toast('Select the lines you want to sort first.',true);return;
    }
    sortPending={...target,text,start,end};
    if(start!==end)showSortSelectionPreview(target);
    else clearSortSelectionPreview();
    const count=text.split('\n').length;
    const scope=start===end?`all ${count} lines`: 'the selected line block';
    $('sortLinesScope').textContent=`${target.label}: sort ${scope}. `+(target.kind==='notes'?'Notes.txt follows its existing autosave behavior.':'Review the result before using Save File.');
    document.querySelector('input[name="sortLinesMode"][value="az"]').checked=true;
    updateSortPreview();
    $('sortLinesDialog').showModal();
  }
  // 066AT: browser editing can be considerably slower than sorting in JS.
  // This unobtrusive, indeterminate bar is deliberately NOT a fabricated %.
  // The renderer gets a frame before applying any large textarea replacement.
  let sortWorking=false;
  const sortPaint=()=>new Promise(resolve=>requestAnimationFrame(resolve));
  function sortProgress(show,label=''){
    const element=$('sortLinesProgress');
    if(!element)return;
    if(label)$('sortLinesProgressLabel').textContent=label;
    element.hidden=!show;
  }
  function commitSortLines(pending,plan){
    const editor=pending.editor;
    const oldValue=editor.value, oldTop=editor.scrollTop, oldLeft=editor.scrollLeft;
    // The native dialog must close before focusing a textarea outside it:
    // document.execCommand('insertText') preserves Notes.txt's native Undo.
    if($('sortLinesDialog').open)closeSortLines();
    editor.focus({preventScroll:true});
    editor.setSelectionRange(plan.start,plan.end);
    let inputSeen=false;
    const monitor=()=>{inputSeen=true;};
    editor.addEventListener('input',monitor);
    try{
      if(pending.kind==='notes'){
        // Notes.txt uses Chromium's native Undo: retain execCommand here.
        let applied=false;
        if(document.execCommand){
          try{applied=!!document.execCommand('insertText',false,plan.value);}catch(_){/* fallback */}
        }
        if(!applied || editor.value===oldValue){
          editor.setRangeText(plan.value,plan.start,plan.end,'end');
        }
      }else{
        // Source editor already has an explicit Undo stack (rememberUndo).
        // execCommand('insertText') becomes disproportionately expensive for
        // large corpora; setRangeText avoids its native per-character history.
        editor.setRangeText(plan.value,plan.start,plan.end,'end');
      }
      if(!inputSeen)editor.dispatchEvent(new Event('input',{bubbles:true}));
    }finally{editor.removeEventListener('input',monitor);}
    // Preserve 066AS behavior: selection disappears only after sorting.
    const pos=plan.selected ? Math.min(editor.value.length,plan.start+plan.value.length) : Math.min(editor.value.length,pending.start);
    editor.setSelectionRange(pos,pos);
    editor.scrollTop=oldTop;editor.scrollLeft=oldLeft;
    return 'Sorted '+plan.sortedLines+' lines. '+(pending.kind==='notes'?'Notes will autosave.':'Save File to keep this change.');
  }
  async function applySortLines(){
    if(state.assistantLock&&sortPending?.kind!=='notes')return;
    if(sortWorking)return;
    const pending=sortPending;
    if(!pending)return;
    const editor=pending.editor;
    if(editor.value!==pending.text){toast('File changed while Sort Lines was open. Open it again.',true);closeSortLines();return;}
    const mode=document.querySelector('input[name="sortLinesMode"]:checked')?.value||'az';
    const plan=sortCurrentPlan(mode);
    if(!plan?.ok || !plan.changed){closeSortLines();return;}
    // Tiny selections keep the existing immediate response and native Undo.
    if(plan.sortedLines<100){
      toast(commitSortLines(pending,plan));
      return;
    }
    sortWorking=true;
    closeSortLines();
    editor.setAttribute('aria-busy','true');
    sortProgress(true,`Sorting ${plan.sortedLines} lines…`);
    try{
      // Give Chrome two rendering frames to paint the activity bar before
      // touching the (potentially costly) live editor and its input handlers.
      await sortPaint();
      await sortPaint();
      if(!editor.isConnected || editor.value!==pending.text){
        toast('The file changed during sorting. Please try again.',true);
        return;
      }
      sortProgress(true,`Updating editor · ${plan.sortedLines} lines…`);
      await sortPaint();
      const notification=commitSortLines(pending,plan);
      sortProgress(true,'Finishing editor update…');
      await sortPaint();
      toast(notification);
    }catch(error){
      toast('Could not sort lines: '+(error?.message||String(error)),true);
    }finally{
      editor.removeAttribute('aria-busy');
      sortProgress(false);
      sortWorking=false;
    }
  }
  function setupSortLines(){
    $('openSortLines').addEventListener('click',openSortLines);
    $('sortLinesClose').addEventListener('click',closeSortLines);
    $('sortLinesCancel').addEventListener('click',closeSortLines);
    $('sortLinesApply').addEventListener('click',applySortLines);
    $('sortLinesDialog').querySelectorAll('input[name="sortLinesMode"]').forEach(input=>
      input.addEventListener('change',updateSortPreview));
    $('sortLinesDialog').addEventListener('close',()=>{
      const previous=sortPending;
      sortPending=null;clearSortSelectionPreview();
      if(previous?.editor.isConnected){
        previous.editor.focus({preventScroll:true});
        previous.editor.setSelectionRange(previous.start,previous.end);
      }
    });
    const tools=$('openSortLines').closest('.app-menu');
    const summary=tools?.querySelector(':scope > summary');
    if(summary){
      // Prevent summary focus from stripping the textarea's native highlight.
      // The visual overlay also persists through showModal(), which must focus
      // a control inside the dialog for keyboard accessibility.
      summary.addEventListener('mousedown',e=>{
        if(e.button!==0)return;
        const target=sortTarget();
        if(target?.editor.selectionStart!==target?.editor.selectionEnd){
          showSortSelectionPreview(target);
          e.preventDefault();
        }
      });
      tools.addEventListener('toggle',()=>{
        if(tools.open){
          const target=sortTarget();
          if(target?.editor.selectionStart!==target?.editor.selectionEnd)showSortSelectionPreview(target);
        }else if(!$('sortLinesDialog').open){
          clearSortSelectionPreview();
        }
      });
      // The sorting action is allowed to change focus only after retaining
      // the selected block; arbitrary document clicks dismiss the visual.
      document.addEventListener('pointerdown',e=>{
        if(!e.target.closest('.app-menu') && !e.target.closest('#sortLinesDialog')){
          if(!$('sortLinesDialog').open)clearSortSelectionPreview();
        }
      });
    }
    for(const id of ['sourceText','rnEditor']){
      const editor=$(id);
      if(editor)editor.addEventListener('scroll',()=>{
        if(sortSelectionPreview?.editor===editor)drawSortSelectionPreview();
      });
    }
    window.addEventListener('resize',()=>{if(sortSelectionPreview)drawSortSelectionPreview();});
    document.addEventListener('focusin',event=>{
      if(event.target?.id==='rnEditor')sortLastEditor='notes';
      if(event.target?.id==='sourceText')sortLastEditor='source';
    });
  }
  // 066DN — Experimental EM Configuration Assistant. The main results tab never changes
  // merely because an assistant dialog opened. Only a confirmed apply opens EM.cfg.
  let emAssistantStatusToken=0;
  async function loadEMAssistantInvitation(){
    const token=++emAssistantStatusToken, project=state.projectPath;
    try{
      const status=await api('/api/em-assistant/status');
      if(token!==emAssistantStatusToken||project!==state.projectPath)return;
      state.emAssistantStatus=status;
      $('emAssistantInvitation').hidden=!(status.invite && state.currentTab==='mappings');
    }catch(err){
      if(token===emAssistantStatusToken){$('emAssistantInvitation').hidden=true;console.warn('EM assistant status:',err.message);}
    }
  }
  const emcaStages=[['structural','Structural Analysis'],['screening','Configuration Screening'],['refinement','Configuration Refinement'],['convergence','Convergence Analysis'],['comparison','Final Comparison']];
  const emcaControls=['emcaConfigurations','emcaWorkers','emcaValidation','emcaIterations','emcaSeed'];
  let emcaJobId=null,emcaSelected=null,emcaStale=false;
  const emcaCandidate=()=>state.emAssistantReport?.candidates.find(row=>row.id===emcaSelected);
  function setEMAssistantBusy(busy,message=''){
    state.emAssistantBusy=busy;
    for(const id of emcaControls)$(id).disabled=busy;
    $('emAssistantAnalyze').disabled=busy;
    $('emAssistantRestore').disabled=busy;
    $('emAssistantClear').disabled=busy||!state.emAssistantReport;
    $('emAssistantApply').disabled=busy||emcaStale||!emcaCandidate()||!state.emAssistantReport?.finalists.includes(emcaSelected);
    $('emAssistantClose').disabled=busy;
    $('emAssistantStatusText').textContent=message;
  }
  function emcaEmpty(){
    $('emAssistantBody').innerHTML='<p>Train and compare independent experimental EM models using a reproducible internal split of saved GOLD. The selected configuration can be applied to EM.cfg before training the official model on all GOLD.</p><p>Existing forbidden and validated mappings are respected. No automatic forbidden mappings are proposed; Rulipop and official EM results are not changed.</p>';
    $('emAssistantAnalyze').textContent='Analyze configurations';
    $('emAssistantApply').textContent='Apply selected configuration…';
    $('emAssistantApply').disabled=true;
    $('emAssistantClear').disabled=true;
  }
  async function openEMAssistant(){
    closeMenus();
    if(state.assistantLock||state.busy||state.emAssistantBusy||!(await ensureSaved()))return;
    try{state.emAssistantStatus=await api('/api/em-assistant/status');}
    catch(err){toast('EM Assistant needs the updated Python server: '+err.message,true);return;}
    const dialog=$('emAssistantDialog');
    state.emAssistantMode='analyze';
    $('emAssistantRestore').hidden=!(state.emAssistantStatus?.can_restore);
    $('emAssistantCancel').hidden=true;
    $('emAssistantStatusText').textContent='';
    try{
      const job=await api('/api/em-assistant/experiment/status');
      if(job.status==='completed'&&job.result?.emca_version===1){
        if(emcaJobId!==job.job_id)emcaSelected=job.result.recommended;
        emcaJobId=job.job_id;state.emAssistantReport=job.result;emcaStale=!job.valid;
      }else{state.emAssistantReport=null;emcaJobId=null;emcaSelected=null;emcaStale=false;}
    }catch(err){state.emAssistantReport=null;emcaJobId=null;emcaSelected=null;emcaStale=false;$('emAssistantStatusText').textContent='Could not load retained analysis: '+readableError(err.message);}
    renderEMAssistant();
    if(!dialog.open)dialog.showModal();
    $('emAssistantAnalyze').focus();
  }
  function closeEMAssistant(){
    if(state.emAssistantBusy)return;
    if($('emAssistantDialog').open)$('emAssistantDialog').close();
    state.emAssistantMode='analyze';
  }
  const emcaNumber=(v,digits=4)=>typeof v==='number'&&Number.isFinite(v)?v.toLocaleString('en-US',{maximumFractionDigits:digits,minimumFractionDigits:0}):'—';
  const emcaOp=r=>r.graphemes+' → '+r.phonemes;
  const emcaName=r=>'Configuration '+r.id+(r.reference?' (current parameters)':'');
  function emcaDetails(report,row){
    if(!row)return '';
    const current=report.current,keys=new Map();
    for(const op of current.operations)keys.set(emcaOp(op),[op,null]);
    for(const op of row.operations){const key=emcaOp(op);if(!keys.has(key))keys.set(key,[null,op]);else keys.get(key)[1]=op;}
    return '<div class="emca-review-table"><h3>'+escape(emcaName(row))+'</h3><div class="em-assistant-table-scroll"><table class="em-assistant-table"><thead><tr><th>Operation</th><th>Current initial weight</th><th>Selected initial weight</th><th>Current factor</th><th>Selected factor</th></tr></thead><tbody>'+
      [...keys].map(([key,[before,after]])=>'<tr><td>'+escape(key)+'</td><td>'+emcaNumber(before?.weight,8)+'</td><td>'+emcaNumber(after?.weight,8)+'</td><td>'+emcaNumber(before?.factor,8)+'</td><td>'+emcaNumber(after?.factor,8)+'</td></tr>').join('')+'</tbody></table></div>'+
      '<table class="em-assistant-table"><thead><tr><th>EM setting</th><th>Current</th><th>Selected</th></tr></thead><tbody><tr><td>Smoothing</td><td>'+emcaNumber(current.smoothing,8)+'</td><td>'+emcaNumber(row.smoothing,8)+'</td></tr><tr><td>EM iterations</td><td>'+fmt(current.iterations)+'</td><td>'+fmt(row.iterations)+'</td></tr></tbody></table>'+
      '<p class="rra-small">'+(row.converged?'Convergence criterion met.':'Iteration limit reached; convergence criterion not met.')+' Existing forbidden and validated mappings, validation strength, diagnostic output settings and factors of retained operations are unchanged.</p>'+ (row.paired_difference!==undefined?'<p class="rra-small">Validation log-likelihood difference vs. experimental current parameters: '+emcaNumber(row.paired_difference,6)+' nats/word; paired standard error: '+emcaNumber(row.paired_se,6)+'. Descriptive only; the same validation set was used to select the models.</p>':'')+'</div>';
  }
  function renderEMAssistant(){
    const report=state.emAssistantReport,body=$('emAssistantBody'),row=emcaCandidate();
    if(!report){emcaEmpty();return;}
    const review=state.emAssistantMode==='review';
    $('emAssistantAnalyze').textContent=review?'Back to results':'Analyze configurations';
    $('emAssistantApply').textContent=review?'Confirm & apply':'Apply selected configuration…';
    if(review){
      body.innerHTML='<h3>Confirm selected configuration</h3>'+assistantTimeHTML(report)+emcaDetails(report,row)+
        '<p>Only EM.cfg will be updated and backed up. Existing learned EM mappings remain available as historical results, marked outdated when settings change. Train EM is a separate action using all GOLD. The recommended iteration count is estimated on the internal training partition; convergence on all GOLD may differ.</p>';
    }else{
      const finalistRows=report.finalists.map(id=>report.candidates.find(x=>x.id===id));
      const discrepancy=report.small_sample?'<p class="em-assistant-warning">Small validation sample: ranking is uncertain. Add more GOLD before relying on these results.</p>':'';
      const current=report.candidates.find(x=>x.reference);
      const suggested=finalistRows[0];
      const closeToCurrent=suggested&&!suggested.reference&&current?.supported===suggested.supported&&
        Number.isFinite(suggested.paired_se)&&Math.abs(suggested.paired_difference)<=suggested.paired_se;
      const label=(r)=>escape(emcaName(r))+(r.id===report.recommended?' <strong>· Recommended</strong>':'');
      const trainScore=r=>r.validation_log_probability===undefined?'—':emcaNumber(r.validation_log_probability);
      body.innerHTML=(emcaStale?'<p class="em-assistant-warning">Results outdated. Analyze again before applying.</p>':'')+
        '<h3>Analysis completed</h3>'+assistantTimeHTML(report)+
        '<div class="em-assistant-summary">'+[['Training words',report.train],['Validation words',report.validation],['Configurations',report.candidates.length],['Finalists',finalistRows.length]].map(([k,v])=>'<div><small>'+k+'</small><strong>'+fmt(v)+'</strong></div>').join('')+'</div>'+
        '<p class="rra-small">'+fmt(report.workers)+' experimental worker(s) · Random seed '+fmt(report.seed)+' · Iteration limit '+fmt(report.max_iterations)+' · '+fmt(report.forbidden_count)+' forbidden / '+fmt(report.validated_count)+' validated mappings respected.</p>'+discrepancy+
        (suggested?'<h3>Final configurations ('+finalistRows.length+')</h3><p class="emca-description">Recommended: '+escape(emcaName(suggested))+'. Best learned-path coverage, then highest mean normalized validation log-likelihood among fully evaluated finalists. Higher (closer to zero) is better; differences may be uncertain. The current parameter set is retained as a reference when feasible, trained with the same experimental iteration budget (not the historical model).</p>'+(closeToCurrent?'<p class="rra-small">The difference from the current parameters is small relative to paired validation variability; retaining the current parameters is also reasonable.</p>':'')+
        '<div class="em-assistant-table-scroll"><table class="em-assistant-table emca-table"><thead><tr><th>Selection</th><th>Operations</th><th title="Validation log-likelihood: mean log predictive probability per held-out word; higher is better.">Val. LL</th><th title="Standard error: descriptive variation of per-word validation scores, not an independent test.">SE</th><th title="Validation words with a complete path using learned mappings, before backoff.">Supported</th><th>Iterations</th></tr></thead><tbody>'+
        finalistRows.map(r=>'<tr class="'+(r.id===report.recommended?'emca-recommended':'')+'"><td><label><input type="radio" name="emcaFinalist" data-emca-id="'+r.id+'" '+(r.id===emcaSelected?'checked':'')+' '+(emcaStale?'disabled':'')+'> '+label(r)+'</label></td><td>'+r.operations.length+'</td><td>'+trainScore(r)+'</td><td>'+emcaNumber(r.validation_se)+'</td><td>'+fmt(r.supported)+' / '+fmt(report.validation)+'</td><td>'+fmt(r.iterations)+'<small>'+(r.converged?'Converged':'Limit')+'</small></td></tr>').join('')+'</tbody></table></div>'+
        '<div id="emcaSelectedDetails">'+emcaDetails(report,row)+'</div>':'<h3>No structurally feasible configurations</h3><p>Check the GOLD corpus, current operation set and forbidden mappings, or increase the search budget. No settings can be applied.</p>')+
        (current?.stage==='infeasible'?'<p class="em-assistant-warning">The current operation set cannot align all GOLD words under the saved restrictions. It is shown in the technical details.</p>':'')+
        '<details class="rra-technical"><summary>Technical search details</summary><p>All configurations use the same training and validation split. Structural feasibility is checked on all GOLD; EM parameters are estimated only on training words. Validation selects configurations, so this is not independent test performance.</p>'+
        '<p>The weighted EM path mass is normalized over all possible outputs for each spelling. A common 0.1% geometric-length / uniform-phoneme backoff gives finite scores even for unseen mappings (full backoff when no spelling path exists). Support counts exclude backoff. Convergence: maximum mapping probability change ≤ '+report.convergence_threshold+' for '+report.patience+' consecutive iterations. Mean TV is the mean total variation distance between successive probability distributions per input (lower indicates more stability).</p>'+
        '<p>Screening and refinement retain the best configurations and resume EM from the preceding probabilities; discarded configurations are not eligible for application. Ranking prioritizes learned-path support, then the normalized predictive score and smaller operation/mapping inventory for exact ties. Not a guarantee of linguistic accuracy or global optimality.</p>'+
        '<div class="em-assistant-table-scroll"><table class="em-assistant-table"><thead><tr><th>Configuration</th><th>Stage</th><th>Alignment</th><th>Operations</th><th>Smoothing</th><th>Val. LL</th><th>Iterations</th><th title="Mean total variation between consecutive mapping distributions per input">Mean TV</th><th>Maximum change</th><th>Mappings</th></tr></thead><tbody>'+
        report.candidates.map(r=>'<tr><td>'+escape(emcaName(r))+'<small>'+escape(r.profile)+' weights</small></td><td>'+escape(r.stage)+(r.infeasible_examples.length?'<small>'+escape(r.infeasible_examples.join(', '))+'</small>':'')+'</td><td>'+fmt(r.alignable)+' / '+fmt(report.total)+'</td><td>'+r.operations.map(emcaOp).join(', ')+'</td><td>'+emcaNumber(r.smoothing)+'</td><td>'+trainScore(r)+'</td><td>'+fmt(r.iterations)+'</td><td>'+emcaNumber(r.mean_tv,6)+'</td><td>'+emcaNumber(r.max_change,6)+'</td><td>'+fmt(r.mapping_count)+'</td></tr>').join('')+'</tbody></table></div></details><p class="rra-small">No project files have been modified.</p>';
      body.querySelectorAll('[data-emca-id]').forEach(input=>input.addEventListener('change',()=>{
        emcaSelected=Number(input.dataset.emcaId);
        $('emcaSelectedDetails').innerHTML=emcaDetails(report,emcaCandidate());
        $('emAssistantApply').disabled=emcaStale||!emcaCandidate();
      }));
    }
    setEMAssistantBusy(false,$('emAssistantStatusText').textContent);
  }
  function emcaProgress(job){
    const stageIndex=emcaStages.findIndex(([key])=>key===job.phase),percent=job.progress_percent;
    $('emAssistantBody').innerHTML='<h3>Analysis in progress</h3>'+emcaStages.map(([key,name],i)=>'<p class="rra-stage '+(i<stageIndex?'rra-stage-done':i===stageIndex?'rra-stage-current':'')+'"><span>'+(i<stageIndex?'✓':i===stageIndex?'●':'○')+'</span>'+name+'</p>').join('')+
      '<div class="emca-progress-label"><span>'+escape(job.message||'Preparing saved GOLD…')+'</span><span>'+(Number.isFinite(percent)?fmt(percent)+'% of this stage':'')+'</span></div>'+
      '<progress class="emca-progress" max="100" '+(Number.isFinite(percent)?'value="'+percent+'"':'')+'></progress>'+
      '<p class="rra-small">'+(job.total?fmt(job.completed)+' / '+fmt(job.total)+' configurations checked in this stage':'Preparing experiments…')+'</p><p class="rra-small">Official EM mappings and project input files are unchanged.</p>';
    $('emAssistantStatusText').textContent=job.message||'Analyzing…';
  }
  async function analyzeEMAssistant(){
    if(state.emAssistantBusy)return;
    if(state.emAssistantMode==='review'){state.emAssistantMode='analyzed';renderEMAssistant();return;}
    if(state.dirty){$('emAssistantStatusText').textContent='Save edited files before analysis.';return;}
    const seed=Number($('emcaSeed').value);
    if(!$('emcaSeed').value||!Number.isInteger(seed)||seed<0||seed>2147483647){$('emAssistantStatusText').textContent='Enter a valid nonnegative integer seed.';return;}
    if(!startAnalysisLock('emca'))return;
    let terminal=false;
    state.emAssistantReport=null;emcaSelected=null;emcaJobId=null;emcaStale=false;
    setEMAssistantBusy(true,'Starting experiments…');
    $('emAssistantCancel').hidden=false;$('emAssistantCancel').disabled=false;
    emcaProgress({phase:'preparing',message:'Reading saved EM inputs…'});
    try{
      let job=await api('/api/em-assistant/experiment/start',{method:'POST',body:JSON.stringify({
        configurations:Number($('emcaConfigurations').value),workers:Number($('emcaWorkers').value),validation_percent:Number($('emcaValidation').value),max_iterations:Number($('emcaIterations').value),seed
      })});
      const id=job.job_id;
      while(job.status==='running'){emcaProgress(job);await new Promise(r=>setTimeout(r,350));job=await api('/api/rules/discover/status');if(job.job_id!==id)throw new Error('Analysis replaced by another job.');}
      terminal=true;
      if(job.status==='completed'&&job.result?.emca_version===1){
        state.emAssistantReport=job.result;emcaJobId=id;emcaSelected=job.result.recommended;state.emAssistantMode='analyzed';
        $('emAssistantStatusText').textContent='Analysis complete. No project files changed.';
      }else if(job.status==='cancelled')$('emAssistantStatusText').textContent='Analysis cancelled. No project files changed.';
      else throw new Error(job.error||'Analysis failed.');
    }catch(err){$('emAssistantStatusText').textContent='Analysis failed: '+readableError(err.message);}
    finally{
      if(terminal)releaseAnalysisLock('emca');else void reconcileAnalysisLock('emca');
      $('emAssistantCancel').hidden=true;setEMAssistantBusy(false,$('emAssistantStatusText').textContent);renderEMAssistant();$('emAssistantBody').scrollTop=0;
    }
  }
  async function applyEMAssistant(){
    if(state.emAssistantBusy||emcaStale||!emcaCandidate()||state.dirty||state.assistantLock)return;
    if(state.emAssistantMode!=='review'){state.emAssistantMode='review';renderEMAssistant();$('emAssistantBody').scrollTop=0;return;}
    setEMAssistantBusy(true,'Safely updating EM.cfg…');
    try{
      const result=await api('/api/em-assistant/experiment/apply',{method:'POST',body:JSON.stringify({job_id:emcaJobId,candidate_id:emcaSelected})});
      $('emAssistantDialog').close();state.emAssistantMode='analyze';state.emAssistantReport=null;emcaSelected=null;emcaJobId=null;
      if(!result.changed){toast('EM.cfg already matches the selected configuration.');return;}
      if(state.activeFile==='em_cfg')state.activeFile=null;
      await openFile('em_cfg');
      state.emInputEdited=true;updateEMRetrainHint();loadEMAssistantInvitation();
      toast(result.warning||'EM.cfg updated and backed up. Previous EM results preserved. Train EM separately.');
    }catch(err){
      emcaStale=true;state.emAssistantMode='analyzed';
      $('emAssistantStatusText').textContent='Cannot apply: '+readableError(err.message);
      renderEMAssistant();
    }finally{setEMAssistantBusy(false,$('emAssistantStatusText').textContent);}
  }
  async function dismissEMAssistant(){
    try{await api('/api/em-assistant/dismiss',{method:'POST'});$('emAssistantInvitation').hidden=true;
      if(state.emAssistantStatus)state.emAssistantStatus.dismissed=true;
    }catch(err){toast('Cannot save assistant preference: '+err.message,true);}
  }
  async function restoreEMAssistant(){
    if(state.emAssistantBusy)return;
    if(!window.confirm('Restore the EM.cfg version saved before the most recent EM Assistant application? A backup of the current file will also be created.'))return;
    if(!(await ensureSaved()))return;
    setEMAssistantBusy(true,'Restoring previous configuration…');
    try{
      const current=await api('/api/config/em_cfg');
      await api('/api/em-assistant/restore',{method:'POST',body:JSON.stringify({expected_config_sha:current.sha})});
      $('emAssistantDialog').close();
      state.emAssistantReport=null;emcaSelected=null;emcaStale=true;
      if(state.activeFile==='em_cfg')state.activeFile=null;
      await openFile('em_cfg');
      state.emInputEdited=true;updateEMRetrainHint();loadEMAssistantInvitation();
      toast('Previous EM.cfg restored. A backup of the replaced version was saved.');
    }catch(err){toast('Cannot restore EM.cfg: '+err.message,true);}
    finally{setEMAssistantBusy(false);}
  }
  function setupEMAssistant(){
    $('openEMAssistant').addEventListener('click',openEMAssistant);
    $('emAssistantEditorShortcut').addEventListener('click',openEMAssistant);
    $('emAssistantInviteOpen').addEventListener('click',openEMAssistant);
    $('emAssistantInviteDismiss').addEventListener('click',dismissEMAssistant);
    $('emAssistantClose').addEventListener('click',closeEMAssistant);
    $('emAssistantDialog').addEventListener('cancel',e=>{if(state.emAssistantBusy)e.preventDefault();});
    $('emAssistantAnalyze').addEventListener('click',analyzeEMAssistant);
    $('emAssistantApply').addEventListener('click',applyEMAssistant);
    $('emAssistantClear').addEventListener('click',async()=>{
      if(state.emAssistantBusy)return;
      try{if(emcaJobId)await api('/api/em-assistant/experiment/clear',{method:'POST',body:JSON.stringify({job_id:emcaJobId,candidate_id:0})});}
      catch(err){$('emAssistantStatusText').textContent='Cannot clear results: '+readableError(err.message);return;}
      state.emAssistantReport=null;emcaSelected=null;emcaJobId=null;emcaStale=false;state.emAssistantMode='analyze';
      emcaEmpty();$('emAssistantStatusText').textContent='Results cleared.';
    });
    $('emAssistantCancel').addEventListener('click',async()=>{
      if(!state.emAssistantBusy)return;
      $('emAssistantCancel').disabled=true;
      try{await api('/api/rules/discover/cancel',{method:'POST'});}
      catch(err){$('emAssistantStatusText').textContent='Cannot cancel: '+readableError(err.message);$('emAssistantCancel').disabled=false;}
    });
    $('emAssistantRestore').addEventListener('click',restoreEMAssistant);
  }
  // 066CC: separate non-destructive assistant, with the shared analysis job lock.
  function setupFloatingAssistant(dialog,geometryKey){
    const header=dialog.querySelector('.em-assistant-head');
    let geometry=null, drag=null, resizing=null;
    try{geometry=JSON.parse(localStorage.getItem(geometryKey)||'null');}catch{}
    function clampGeometry(g){
      const vw=window.innerWidth, vh=window.innerHeight, margin=8;
      const width=Math.min(vw-2*margin,Math.max(Math.min(360,vw-2*margin),g.width));
      const height=Math.min(vh-2*margin,Math.max(Math.min(300,vh-2*margin),g.height));
      return {width,height,left:Math.max(margin,Math.min(vw-width-margin,g.left)),top:Math.max(margin,Math.min(vh-height-margin,g.top))};
    }
    function applyGeometry(g){
      const fit=clampGeometry(g);
      for(const [k,v] of Object.entries(fit))dialog.style[k]=`${v}px`;
    }
    function captureGeometry(){
      if(!dialog.open)return;
      const {left,top,width,height}=dialog.getBoundingClientRect();
      if(!width||!height)return;
      geometry={left,top,width,height};
      try{localStorage.setItem(geometryKey,JSON.stringify(geometry));}catch{}
    }
    function positionWindow(){
      const w=Math.min(620,Math.floor(innerWidth*.46)), h=Math.min(720,Math.floor(innerHeight*.79));
      const defaults={width:Math.max(360,w),height:Math.max(300,h),left:innerWidth-Math.max(360,w)-16,top:90};
      applyGeometry(geometry&&['left','top','width','height'].every(k=>Number.isFinite(geometry[k]))?geometry:defaults);
    }
    header.addEventListener('pointerdown',e=>{
      if(e.button!==0||resizing||e.target.closest('button'))return;
      const r=dialog.getBoundingClientRect();drag={id:e.pointerId,x:e.clientX,y:e.clientY,left:r.left,top:r.top,width:r.width,height:r.height};
      header.setPointerCapture(e.pointerId);e.preventDefault();
    });
    header.addEventListener('pointermove',e=>{
      if(!drag||e.pointerId!==drag.id)return;
      applyGeometry({...drag,left:drag.left+e.clientX-drag.x,top:drag.top+e.clientY-drag.y});
    });
    function endDrag(e){if(drag&&e.pointerId===drag.id){drag=null;captureGeometry();}}
    header.addEventListener('pointerup',endDrag);header.addEventListener('pointercancel',endDrag);header.addEventListener('lostpointercapture',endDrag);
    // Match the eight-sided floating editor resize interaction. The opposite
    // edge remains fixed; handles are inside the border so no overlay blocks the editor.
    for(const edge of ['n','ne','e','se','s','sw','w','nw']){
      const handle=document.createElement('div');
      handle.className=`rra-resize-edge rra-resize-${edge}`;
      handle.dataset.edge=edge;
      handle.title=`Drag to resize (${edge})`;
      handle.setAttribute('aria-hidden','true');
      dialog.appendChild(handle);
      handle.addEventListener('pointerdown',e=>{
        if(e.button!==0||drag||resizing)return;
        e.preventDefault();e.stopPropagation();
        const r=dialog.getBoundingClientRect();
        resizing={id:e.pointerId,x:e.clientX,y:e.clientY,left:r.left,top:r.top,right:r.right,bottom:r.bottom,width:r.width,height:r.height};
        handle.setPointerCapture(e.pointerId);
      });
      handle.addEventListener('pointermove',e=>{
        if(!resizing||e.pointerId!==resizing.id)return;
        const r=resizing, dx=e.clientX-r.x, dy=e.clientY-r.y, margin=8;
        const clamp=(v,lo,hi)=>Math.max(lo,Math.min(hi,v));
        const minW=Math.min(360,innerWidth-2*margin),minH=Math.min(300,innerHeight-2*margin);
        let left=r.left,top=r.top,width=r.width,height=r.height;
        if(edge.includes('w')){left=clamp(r.left+dx,margin,r.right-minW);width=r.right-left;}
        else if(edge.includes('e'))width=clamp(r.width+dx,minW,innerWidth-margin-r.left);
        if(edge.includes('n')){top=clamp(r.top+dy,margin,r.bottom-minH);height=r.bottom-top;}
        else if(edge.includes('s'))height=clamp(r.height+dy,minH,innerHeight-margin-r.top);
        applyGeometry({left,top,width,height});
      });
      const end=e=>{if(resizing&&e.pointerId===resizing.id){resizing=null;captureGeometry();}};
      handle.addEventListener('pointerup',end);handle.addEventListener('pointercancel',end);handle.addEventListener('lostpointercapture',end);
    }
    if(typeof ResizeObserver!=='undefined')new ResizeObserver(()=>{
      if(!dialog.open)return;
      const r=dialog.getBoundingClientRect(), fit=clampGeometry(r);
      if(Math.abs(r.left-fit.left)>1||Math.abs(r.top-fit.top)>1||Math.abs(r.width-fit.width)>1||Math.abs(r.height-fit.height)>1)applyGeometry(fit);
      captureGeometry();
    }).observe(dialog);
    window.addEventListener('resize',()=>{if(dialog.open){positionWindow();captureGeometry();}});
    function raiseWindow(){for(const other of document.querySelectorAll('dialog.assistant-floating[open]'))other.classList.toggle('assistant-front',other===dialog);}
    dialog.addEventListener('pointerdown',raiseWindow);
    return {positionWindow,captureGeometry,raiseWindow};
  }
  function setupRuleRefinement(){
    const dialog=$('ruleRefinementDialog'),body=$('refinementBody'),status=$('refinementStatus');
    const {positionWindow,captureGeometry,raiseWindow}=setupFloatingAssistant(dialog,'sweetg2p.rra.window.v1');
    const hashKeys=['rules','corpus','graphemes','phonemes','exceptions','g2p_cfg','project_cfg'];
    const storageKey='sweetg2p.rra.results.v3'; // Old reports predate the neutral-reassignment filter.
    const retained=new Map(), limit=20;
    const strategyControl=$('refinementStrategy'),modes=['correction','generalization'];
    const settingIds=['refinementLimit','refinementMaxReplacements','refinementContext'];
    const defaults=Object.fromEntries(settingIds.map(id=>[id,$(id).value]));
    const captureSettings=()=>Object.fromEntries(settingIds.map(id=>[id,$(id).value]));
    function applySettings(settings){for(const id of settingIds){const value=settings?.[id];$(id).value=Array.from($(id).options).some(o=>o.value===value)?value:defaults[id];}}
    let activeMode='correction',loaded=false;
    let report=null,project=null,busy=false,previous=false,checking=false,copying=false,checkToken=0,changedDuringRun=false,scroll=0,page=0,tab='included',storageNotice='';
    const matches=(a,b)=>Boolean(a&&b&&hashKeys.every(k=>typeof a[k]==='string'&&a[k]===b[k]));
    const hasBlock=r=>r?.refinement_version===1&&Array.isArray(r.candidates)&&r.compatible_block&&Array.isArray(r.compatible_block.included)&&Array.isArray(r.compatible_block.excluded)&&matches(r.input_hashes,r.input_hashes);
    const block=()=>report?.compatible_block;
    const available=()=>Boolean(report&&block()?.count&&typeof block().proposed_source==='string');
    // Older v3 rows held a single report. Keep the same storage key to
    // recover them, but store an independent snapshot for each strategy.
    // Correction reports from the existing backend omit the strategy field.
    const reportMode=r=>r?.strategy==='generalization'?'generalization':r?.strategy===undefined||r?.strategy==='correction'?'correction':null;
    const validFor=(r,m)=>hasBlock(r)&&reportMode(r)===m;
    const validRow=row=>Boolean(row&&(row.strategySnapshots===1&&row.modes&&typeof row.modes==='object'||hasBlock(row.report)&&reportMode(row.report)));
    function compactRecord(row,fits){
      if(row.strategySnapshots!==1)return null;
      // If IndexedDB is unavailable, one oversized report must not evict
      // the other strategy's smaller report or its configuration.
      const compact={...row,modes:Object.fromEntries(modes.filter(m=>row.modes[m]).map(m=>[m,{...row.modes[m],report:null,page:0,tab:'included',scroll:0}]))};
      if(!fits(compact))return null;
      for(const m of [row.active,...modes.filter(m=>m!==row.active)]){
        if(!row.modes[m]?.report)continue;
        const trial={...compact,modes:{...compact.modes,[m]:row.modes[m]}};
        if(fits(trial))compact.modes=trial.modes;
      }
      return compact;
    }
    const reportStore=assistantReportStore(storageKey,retained,hasBlock,validRow,compactRecord);
    function getRecord(path){
      const row=retained.get(path);
      if(row?.strategySnapshots===1)return row;
      if(row&&hasBlock(row.report)&&reportMode(row.report)){
        const m=reportMode(row.report),b=row.report.compatible_block;
        const asOption=(value,fallback)=>value===null?'all':Number.isInteger(value)?String(value):fallback;
        // Recover the known historical budgets; old reports did not store max_context.
        return {strategySnapshots:1,active:m,modes:{[m]:{...row,settings:{...defaults,
          refinementLimit:asOption(row.report.search_budget,defaults.refinementLimit),
          refinementMaxReplacements:asOption(b.max_replacements,defaults.refinementMaxReplacements)}}}};
      }
      return {strategySnapshots:1,active:'correction',modes:{}};
    }
    function persist(){
      const expected=report,p=project,m=activeMode,result=reportStore.save(p);
      if(typeof result==='string'){storageNotice=result;return;}
      return result.then(note=>{if(report===expected&&project===p&&activeMode===m)storageNotice=note;});
    }
    function remember(write=true){
      if(!project||!loaded)return;
      const record=getRecord(project);
      const snapshot={report,page,tab,scroll,settings:captureSettings()};
      retained.delete(project);retained.set(project,{strategySnapshots:1,active:activeMode,modes:{...record.modes,[activeMode]:snapshot}});
      while(retained.size>3)retained.delete(retained.keys().next().value);
      if(write)return persist();
    }
    function restore(path,mode){
      project=path;const record=getRecord(path);
      activeMode=modes.includes(mode)?mode:modes.includes(record.active)?record.active:'correction';
      const saved=record.modes[activeMode];
      report=validFor(saved?.report,activeMode)?saved.report:null;
      page=report?saved.page||0:0;tab=report&&saved.tab==='excluded'?'excluded':'included';scroll=report?saved.scroll||0:0;
      previous=Boolean(report);storageNotice='';strategyControl.value=activeMode;applySettings(saved?.settings);syncStrategy();
    }
    function present(){
      render();body.scrollTop=scroll;
      status.textContent=report?(state.dirty?'Save changes before rechecking.':'Checking retained analysis…'):'Ready to analyze saved GOLD.';
      if(report&&!state.dirty)void revalidate();
    }
    function controls(){
      const lock=Boolean(state.assistantLock),blocked=busy||checking||copying||lock;
      for(const id of ['refinementStrategy','refinementLimit','refinementMaxReplacements','refinementContext','refinementClear','ruleRefinementClose'])$(id).disabled=blocked;
      $('refinementClear').disabled=blocked||!report;
      $('refinementAnalyze').disabled=blocked||state.dirty||state.busy;
      $('refinementCancel').hidden=!busy;
      $('refinementBlockCopy').hidden=!available();$('refinementBlockCopy').disabled=blocked||previous||state.dirty||!available();
      const recheck=$('refinementRecheck');if(recheck)recheck.disabled=blocked||state.dirty;
      const warning=$('refinementPreviousWarning');if(warning)warning.hidden=!previous&&!checking;
      const text=$('refinementWarningText');if(text)text.textContent=checking?'Checking saved inputs…':'Results outdated or not revalidated. Save or restore the original inputs, then recheck, or analyze again.';
    }
    state.refinementRefreshControls=controls;
    function invalidate(){++checkToken;checking=false;previous=Boolean(report);controls();}
    state.refinementSourceChanged=()=>{if(busy)changedDuringRun=true;if(report){invalidate();if(dialog.open&&!busy)status.textContent='Results outdated. Save changes, then recheck or analyze again.';}else controls();};
    state.refinementSavedInputsChanged=()=>{if(dialog.open&&report&&!busy)queueMicrotask(()=>{if(dialog.open&&report&&!state.dirty&&!busy)void revalidate();});else controls();};
    state.refinementProjectChanged=path=>{
      invalidate();
      if(project!==path){
        if(dialog.open){scroll=body.scrollTop;captureGeometry();dialog.close();}
        remember();project=path;loaded=false;report=null;page=0;tab='included';scroll=0;previous=false;body.replaceChildren();controls();
      }else if(dialog.open&&!busy)status.textContent='Results outdated. Recheck saved inputs.';
    };
    async function revalidate(){
      if(!report||busy||checking||copying||state.dirty||state.assistantLock||project!==(state.assistantProjectKey||state.projectPath))return false;
      const expected=report,p=project,revision=state.editRevision,token=++checkToken;
      const current=()=>token===checkToken&&report===expected&&project===p&&(state.assistantProjectKey||state.projectPath)===p&&revision===state.editRevision&&!state.dirty&&!state.assistantLock;
      checking=true;previous=true;controls();status.textContent='Checking saved inputs…';
      try{const hashes=await api('/api/rules/unused/inputs');if(!current())return false;previous=!matches(hashes,expected.input_hashes);status.textContent=previous?'Results outdated. Analyze again or restore the saved inputs.':'Retained analysis is current. No files changed.'+storageNotice;return !previous;}
      catch(err){if(current())status.textContent='Could not verify saved inputs: '+readableError(err.message);return false;}
      finally{if(token===checkToken){checking=false;controls();}}
    }
    async function navigate(c){
      const p=project,expected=report;if(p!==(state.assistantProjectKey||state.projectPath)||busy)return;
      if(!(await openFile('rules'))||state.activeFile!=='rules'||(state.assistantProjectKey||state.projectPath)!==p||report!==expected||!dialog.open)return;
      const hits=[];$('sourceText').value.split('\n').forEach((line,i)=>{if(line.replace(/\r$/,'')===c.original)hits.push(i+1);});
      const line=!previous&&!state.dirty&&hits.includes(c.line)?c.line:hits.length===1?hits[0]:null;
      if(!line){status.textContent=hits.length?'Original line is ambiguous.':'Original rule no longer matches the editor.';return;}
      if(selectSourceLine(line))status.textContent=`Selected original rule at line ${line}. No files changed.`;
    }
    function syncStrategy(){const general=$('refinementStrategy').value==='generalization';$('refinementContextLabel').hidden=general;$('refinementCorrectionNote').hidden=general;$('refinementGeneralizationNote').hidden=!general;}
    strategyControl.addEventListener('change',()=>{
      const next=strategyControl.value;
      if(busy||checking||copying||state.assistantLock||!modes.includes(next)){strategyControl.value=activeMode;syncStrategy();return;}
      if(next===activeMode)return;
      scroll=body.scrollTop;remember(false);invalidate();restore(project,next);remember();present();
    });
    for(const id of settingIds)$(id).addEventListener('change',()=>{if(!busy&&!checking&&!copying&&!state.assistantLock){scroll=body.scrollTop;remember();}});

    function showProgress(job){
      const phase=job.phase||'preparing';
      const general=$('refinementStrategy').value==='generalization';
      const order=['preparing',...(general?['generating']:['output_reformulation','context_specialization']),'testing','refinement_ranked','refinement_block','refinement_final','refinement_finished'];
      const step=Math.max(0,order.indexOf(phase));
      const offset=general?0:1;
      const groups=[['Preparing current rule set',0,0],...(general?[['Generating hypotheses',1,1]]:[['Output Reformulation',1,1],['Context Specialization',2,2]]),
        ['Evaluating candidates',2+offset,3+offset],['Building compatible block',4+offset,4+offset],['Final GOLD verification',5+offset,6+offset]];
      const done=Number(job.completed||0),total=Number(job.total||0);
      const measured=['testing','refinement_block','output_reformulation','context_specialization'].includes(phase)&&total>0;
      const units={output_reformulation:'GOLD entries examined',context_specialization:'rules examined',testing:'candidates tested',refinement_block:'proposals reviewed'};
      const value=measured?Math.min(100,Math.max(0,Math.round(100*done/total))):null;
      body.innerHTML=`<section class="discovery-working rra-progress" role="status"><strong>Analysis in progress</strong>${groups.map(([label,start,end])=>`<div class="rra-stage ${step>end?'rra-stage-done':step>=start?'rra-stage-current':''}"><span>${step>end?'✓':step>=start?'●':'○'}</span> ${label}</div>`).join('')}<div class="discovery-working-title"><strong>${escape(job.message||'Reading saved GOLD…')}</strong><span>${value===null?'Working…':value+'% of this stage'}</span></div><div class="discovery-progress-track" role="progressbar" aria-label="Current refinement stage" aria-valuemin="0" aria-valuemax="100" ${value===null?'':`aria-valuenow="${value}"`}><div class="discovery-progress-fill ${value===null?'discovery-progress-indeterminate':''}" ${value===null?'':`style="width:${value}%"`}></div></div><p>${measured?`${fmt(done)} / ${fmt(total)} ${units[phase]}`:'Working on this stage. Analysis is not complete yet.'}</p><p>No project files are modified.</p></section>`;
      status.textContent=job.message||'Analyzing saved GOLD…';
    }
    function generalizationBenefit(b){
      if(report.strategy!=='generalization'||!b.count)return '';
      // Use only included replacements and their FINAL joint trace evidence.
      // Do not sum individual candidate word counts or count excluded rules.
      const candidates=b.included.map(index=>report.candidates[index]);
      const unitsKnown=candidates.every(c=>c?.kind==='generalization'&&Number.isInteger(c.removed_context_units)&&c.removed_context_units>=0);
      const traces=candidates.map(c=>b.new_exact_evidence?.[String(c?.line)]);
      const evidenceKnown=traces.every(words=>Array.isArray(words)&&words.every(w=>typeof w==='string'));
      const units=unitsKnown?candidates.reduce((n,c)=>n+c.removed_context_units,0):null;
      const words=evidenceKnown?new Set(traces.flat()).size:null;
      const stats=[['Rules generalized',b.included.length],['Context units removed',units],['GOLD words with new exact applications',words]];
      return '<section class="rra-generalization-benefit"><h3>Verified generalization benefit</h3><div class="discovery-summary rra-block-summary">'+
        stats.map(([k,v])=>'<div><small>'+k+'</small><strong>'+fmt(v)+'</strong></div>').join('')+
        '</div><p class="rra-small">The included rules apply in broader contexts. Context units count literal characters, category references and word boundaries. GOLD words count distinct spellings with exact output and at least one new application outside an original context, not necessarily newly correct words. Broader applicability is verified on saved GOLD only; generalization to unseen words is not guaranteed.</p>'+
        (!unitsKnown||!evidenceKnown?'<p class="rra-small">Some evidence is unavailable in this retained report. Analyze again to obtain the missing counts.</p>':'')+'</section>';
    }
    function metricTable(b){
      if(!b.count||!b.before||!b.after)return '';
      return assistantImpactTable(b.before,b.after,{heading:'Verified block impact',
        mapsBefore:report.map_rules,mapsAfter:report.map_rules,mapsUnchanged:true,
        regressions:b.metrics?.regressions,primary:report.strategy==='generalization'?'':'INCORRECT'})+
        '<p class="rra-small">Measured jointly on saved GOLD ('+fmt(b.before.total)+' words). No guarantee for unseen words.</p>';
    }
    function emptyBlockSummary(safe){
      const stats=[['Targeted rules',report.targeted_rules],['Hypotheses tested',report.tested],['Valid replacements',report.validated],['Safe proposals',safe]];
      const exhausted=report.stop_reason==='search_exhausted',budget=report.stop_reason==='budget_exhausted';
      const reason=exhausted?'Search exhausted':budget?'Candidate budget reached':'Search stopped';
      const tested=fmt(report.tested),generated=fmt(report.generated);
      const remaining=typeof report.generated==='number'&&typeof report.tested==='number'?Math.max(0,report.generated-report.tested):null;
      const effort=exhausted?(report.generated===0?'No hypotheses were generated by this strategy.':`All ${generated} generated hypotheses were tested.`):budget?`${tested} of ${generated} generated hypotheses were tested. ${remaining===null?'Some hypotheses remain untested.':`Untested hypotheses: ${fmt(remaining)}.`}`:`${tested} of ${generated} generated hypotheses were tested.`;
      const outcome=safe?'Some proposals were individually safe, but none could be included in the verified block. Review the exclusion reasons below.':`No safe ${report.strategy==='generalization'?'context generalizations':'error-reducing refinements'} were found for the current Rulipop among the tested hypotheses.`;
      const next=budget?' Increase the candidate budget or choose All generated hypotheses in Advanced configuration to test the remaining hypotheses.':' This does not rule out improvements after other rule changes or with a different search strategy.';
      return `<div class="discovery-summary rra-block-summary" style="grid-template-columns:repeat(2,minmax(0,1fr))">${stats.map(([k,v])=>`<div><small>${k}</small><strong>${fmt(v)}</strong></div>`).join('')}</div><h3>${reason}</h3><p>${effort}</p><p>${outcome}${next}</p>${report.reassignment_only_count?`<p>${fmt(report.reassignment_only_count)} neutral hypotheses omitted: all new exact applications already had the identical mapping.</p>`:''}<p class="rra-small">Nothing to copy.</p>`;
    }
    function refinementBenefit(c,b,reason){
      const general=c.kind==='generalization', improvement=c.gain>0||c.phoneme_errors_reduced>0;
      const label=improvement?'Transcription improvement':general?'Structural generalization':'Measured refinement';
      const joint=!reason&&general?b.new_exact_evidence?.[String(c.line)]:null;
      const why=general?(improvement?'Broader context with measured transcription improvement.': 'Broader context with new exact GOLD evidence; predictions unchanged in the individual trial.'):'Improves exact words or phoneme errors in the individual trial.';
      const mapping=general&&typeof c.exact_application_sites==='number'?`<p class="rra-small">${fmt(c.exact_application_sites)} new exact application sites · ${fmt(c.reassigned_application_sites)} already had the identical mapping · ${fmt(c.new_mapping_words)} GOLD words with a different mapping or segmentation at a new site.</p>`:'';
      return `<div class="rra-benefit"><p><strong>Reason for proposal: ${label}</strong></p><p>${why}</p><p class="rra-small">${fmt(c.gain)} newly correct words · ${fmt(c.phoneme_errors_reduced)} phoneme errors reduced${general?` · ${fmt(c.removed_context_units)} context units removed · ${fmt(c.new_exact_words)} words with new exact rule applications`:''}</p>${mapping}${Array.isArray(joint)?`<p class="rra-small">Jointly verified: ${fmt(joint.length)} GOLD words with new exact rule applications.</p>`:''}</div>`;
    }
    function render(){
      if(!report){body.innerHTML='<p>Analyze saved GOLD and Rulipop to find a single compatible block of rule replacements.</p><p>Review the proposals, then copy the complete revised Rulipop. No project files are modified.</p>';controls();return;}
      const b=block(),included=b.included,excluded=b.excluded;
      const searchDetail=b.count&&Number.isInteger(report.generated)&&Number.isInteger(report.tested)?'<p class="rra-small">'+fmt(report.tested)+' of '+fmt(report.generated)+' generated hypotheses tested.'+(report.stop_reason==='budget_exhausted'?' Candidate budget reached. More hypotheses remain untested.':'')+'</p>':'';
      const budgetLimited=excluded.filter(x=>x.reason?.startsWith('Block limit (')).length;
      const blockLimitNote=budgetLimited?'<p class="em-assistant-warning">Accepted-replacement limit reached. '+fmt(budgetLimited)+' remaining eligible proposals were not tested for block compatibility.</p>':'';
      const items=tab==='included'?included.map(index=>({index})):excluded;
      const pages=Math.max(1,Math.ceil(items.length/limit));page=Math.max(0,Math.min(page,pages-1));
      const cards=items.slice(page*limit,(page+1)*limit).map(({index,reason})=>{const c=report.candidates[index];if(!c)return '';return `<section class="discovery-card rra-proposal"><h3>#${index+1} · <button class="refinement-line-link" type="button" data-refinement-line="${index}">Line ${fmt(c.line)} ↗</button> · <span class="${reason?'rra-excluded':'discovery-safe'}">${reason?'Excluded':'Included'}</span></h3><p><strong>Original:</strong> <code>${escape(c.original)}</code></p><p><strong>Replacement:</strong> <code>${escape(c.replacement)}</code></p>${reason?`<p class="rra-excluded">${escape(reason)}</p>`:''}${refinementBenefit(c,b,reason)}<details><summary>Individual evidence (before block verification)</summary><p>+${fmt(c.gain)} exact · ${fmt(c.regressions)} regressions · ${fmt(c.phoneme_errors_reduced)} phoneme errors reduced · ${fmt(c.lost_covered)} lost coverage</p>${c.kind==='generalization'?`<p>${fmt(c.removed_context_units)} context units removed · ${fmt(c.new_exact_words)} GOLD words with new exact rule applications</p>${(c.new_exact_examples||[]).map(x=>`<p><strong>${escape(x.word)}</strong> · ${escape(x.gold)}</p>`).join('')}`:''}${(c.examples||[]).map(x=>`<p><strong>${escape(x.word)}</strong> · GOLD: ${escape(x.gold)}<br>Before: ${escape(x.before)} → ${escape(x.after)}</p>`).join('')}</details></section>`;}).join('');
      body.innerHTML=`<p id="refinementPreviousWarning" class="em-assistant-warning" ${previous||checking?'':'hidden'}><span id="refinementWarningText"></span> <button id="refinementRecheck" class="mini-btn" type="button">Recheck saved inputs</button></p><h3>Analysis completed · ${report.strategy==='generalization'?'Context Generalization':'Transcription Error Reduction'}</h3>${assistantTimeHTML(report)}${b.count?`<div class="discovery-summary rra-block-summary">${[['Safe proposals',included.length+excluded.length],['Compatible',included.length],['Excluded',excluded.length]].map(([k,v])=>`<div><small>${k}</small><strong>${fmt(v)}</strong></div>`).join('')}</div>${generalizationBenefit(b)}${metricTable(b)}${searchDetail}${blockLimitNote}`:emptyBlockSummary(included.length+excluded.length)}${included.length||excluded.length?`<div class="rra-tabs" role="group" aria-label="Proposed replacements"><button type="button" class="mini-btn" data-refinement-tab="included" aria-pressed="${tab==='included'}">Included (${fmt(included.length)})</button><button type="button" class="mini-btn" data-refinement-tab="excluded" aria-pressed="${tab==='excluded'}">Excluded (${fmt(excluded.length)})</button></div>${cards||'<p>No proposals in this view.</p>'}${pages>1?`<div class="discovery-controls"><button class="mini-btn" data-refinement-page="-1" ${page===0?'disabled':''}>Previous</button><span>Page ${page+1} / ${pages}</span><button class="mini-btn" data-refinement-page="1" ${page+1>=pages?'disabled':''}>Next</button></div>`:''}`:''}<details class="rra-technical"><summary>Technical search details</summary><p>${fmt(report.targeted_rules)} targeted rules · ${fmt(report.generated)} hypotheses generated · ${fmt(report.tested)} tested · ${fmt(report.validated)} valid · ${fmt(report.other_measured_proposals??(report.candidates.length-included.length-excluded.length))} other measured proposals not initially eligible.</p>${report.reassignment_only_count?`<p>${fmt(report.reassignment_only_count)} neutral hypotheses omitted: all new exact applications already had the identical mapping. This is not proof of rule redundancy outside GOLD.</p>`:''}${b.count?'<p>One greedy block, in ranked order. Other compatible combinations may exist.</p>':''}</details><p class="rra-small">No project files have been modified.${b.count?' Copy the full revised Rulipop, paste it in the editor, save, then run Evaluate Rules.':''}</p>`;
      controls();
    }
    $('openRuleRefinement').addEventListener('click',async()=>{
      closeMenus();if(reportStore.ready)await reportStore.ready;
      if(dialog.open){raiseWindow();return;}if(busy||checking||copying||state.assistantLock||state.busy)return;
      const path=state.assistantProjectKey||state.projectPath;
      if(project!==path)remember();
      invalidate();restore(path);loaded=true;positionWindow();dialog.show();raiseWindow();present();
    });
    function closeWindow(){if(busy||checking||copying)return;scroll=body.scrollTop;remember();captureGeometry();dialog.close();}
    $('ruleRefinementClose').addEventListener('click',closeWindow);dialog.addEventListener('cancel',e=>{e.preventDefault();closeWindow();});dialog.addEventListener('keydown',e=>{if(e.key==='Escape'){e.preventDefault();e.stopPropagation();closeWindow();}});
    $('refinementClear').addEventListener('click',async()=>{
      if(busy||checking||copying||state.assistantLock)return;
      invalidate();report=null;previous=false;page=0;tab='included';scroll=0;storageNotice='';
      const p=project,m=activeMode,clearing=remember();render();body.scrollTop=0;status.textContent='Results cleared.';
      if(clearing)await clearing;
      if(project===p&&activeMode===m&&!report&&storageNotice)status.textContent='Results cleared in memory. Browser storage could not be updated.';
    });
    body.addEventListener('click',async e=>{const btn=e.target.closest('button');if(!btn||busy)return;if(btn.id==='refinementRecheck'){void revalidate();return;}if(btn.dataset.refinementTab){tab=btn.dataset.refinementTab;page=0;const y=body.scrollTop;render();body.scrollTop=y;remember();return;}if(btn.dataset.refinementPage){page+=Number(btn.dataset.refinementPage);render();body.querySelector('.rra-tabs')?.scrollIntoView({block:'start'});remember();return;}if(btn.dataset.refinementLine!==undefined){const c=report?.candidates[Number(btn.dataset.refinementLine)];if(c)await navigate(c);}});
    $('refinementBlockCopy').addEventListener('click',async()=>{
      if(!available()||previous||busy||checking||copying||state.dirty||state.assistantLock||project!==(state.assistantProjectKey||state.projectPath))return;
      const expected=report,p=project,revision=state.editRevision,token=checkToken;
      const current=()=>report===expected&&project===p&&(state.assistantProjectKey||state.projectPath)===p&&revision===state.editRevision&&token===checkToken&&!previous&&!state.dirty&&!state.assistantLock;
      copying=true;controls();status.textContent='Checking saved inputs before copying…';
      try{const hashes=await api('/api/rules/unused/inputs');if(!current())return;if(!matches(hashes,expected.input_hashes)){invalidate();status.textContent='Results outdated. Nothing copied.';return;}await copyBriefText(expected.compatible_block.proposed_source);if(current()){status.textContent='Reviewed Rulipop copied. No files changed.';toast('Reviewed Rulipop copied.');}}
      catch(err){if(current())status.textContent='Copy failed: '+readableError(err.message);}
      finally{copying=false;controls();}
    });
    $('refinementAnalyze').addEventListener('click',async()=>{
      if(busy||checking||copying||state.assistantLock||state.busy||state.dirty)return;
      if(!startAnalysisLock('rra'))return;let terminal=false;const runProject=(state.assistantProjectKey||state.projectPath),runMode=activeMode;changedDuringRun=false;invalidate();busy=true;controls();$('refinementCancel').disabled=false;showProgress({phase:'preparing',message:'Starting analysis…'});body.scrollTop=0;
      try{let job=await api('/api/rules/refine/start',{method:'POST',body:JSON.stringify({max_candidates:candidateBudget($('refinementLimit').value),max_replacements:candidateBudget($('refinementMaxReplacements').value),max_context:Number($('refinementContext').value),mode:'standard',strategy:$('refinementStrategy').value,compatible_block:true})});const id=job.job_id;
        while(job.status==='running'){showProgress(job);await new Promise(resolve=>setTimeout(resolve,250));job=await api('/api/rules/discover/status');if(job.job_id!==id)throw new Error('Analysis was replaced by another job.');}
        terminal=true;if(runProject!==(state.assistantProjectKey||state.projectPath))return;
        if(job.status==='completed'&&runMode===activeMode&&validFor(job.result,runMode)){report=job.result;previous=changedDuringRun||state.dirty;tab='included';page=0;scroll=0;await remember();status.textContent=previous?'Results outdated due to editor changes.':`Analysis complete. Compatible block: ${block().count} replacements. No files changed.`+storageNotice;}
        else if(job.status==='cancelled'){previous=Boolean(report);status.textContent='Analysis cancelled. Previous results retained; no files changed.';}
        else throw new Error(job.error||'Analysis failed.');
      }catch(err){previous=Boolean(report);status.textContent='Analysis failed: '+readableError(err.message);}
      finally{if(terminal)releaseAnalysisLock('rra');else void reconcileAnalysisLock('rra');busy=false;render();body.scrollTop=0;}
    });
    $('refinementCancel').addEventListener('click',async()=>{if(!busy)return;$('refinementCancel').disabled=true;try{await api('/api/rules/discover/cancel',{method:'POST'});}catch(err){status.textContent='Cancellation failed: '+readableError(err.message);$('refinementCancel').disabled=false;}});
    syncStrategy();controls();
  }
  function setupMaintenance(){
    const dialog=$('maintenanceDialog'),body=$('maintenanceBody'),status=$('maintenanceStatus');
    const ui=setupFloatingAssistant(dialog,'sweetg2p.rsma.window.v1');
    const strategy=$('maintenanceStrategy'),copy=$('maintenanceCopy'),cancel=$('maintenanceCancel');
    const simple=()=>strategy.value==='simplify';
    const name=()=>simple()?'Rule Set Simplification':'Conflict Resolution';
    const hashes=['rules','corpus','graphemes','phonemes','exceptions','g2p_cfg','project_cfg'];
    const labels={unused:'Unused rule',redundancy:'Redundant rule',merge:'Rule merging',
      deactivation:'Conflicting rule deactivation',constraint:'Context restriction',
      context_disambiguation:'Context disambiguation',context_refinement:'Context specialization',gold_mapping:'GOLD-based mapping'};
    const riskLabels={regressions:'Previously exact',lost_covered:'Lost coverage',new_incorrect:'Newly covered but incorrect',phoneme_worsened:'More phoneme errors'};
    const explanation='<p class="rra-small">Conflict Resolution prioritizes resolving rule conflicts. A transition from CONFLICT to INCORRECT is considered a valid improvement because it produces a complete, unambiguous transcription, even if it does not yet match GOLD. Remaining transcription errors can subsequently be addressed using Transcription Error Reduction in the Rule Refinement Assistant.</p>';
    let project=null,report=null,selected=-1,busy=false,checking=false,stale=false,revision=0,jobId=null;
    const retained=new Map();
    const proposal=()=>report?.explore?report.alternatives[selected]:report;
    const blocked=()=>busy||checking||Boolean(state.assistantLock);
    const unsafe=()=>blocked()||stale||state.dirty||state.busy||state.savePromise||project!==(state.assistantProjectKey||state.projectPath);
    function controls(){
      const lock=blocked();
      for(const id of ['maintenanceClose','maintenanceStrategy','maintenanceCycles','maintenanceBudget','maintenanceRisk'])$(id).disabled=lock;
      $('maintenanceClear').disabled=lock||!report;
      $('maintenanceAnalyze').disabled=lock||state.busy||state.dirty;
      cancel.hidden=!busy;cancel.disabled=!jobId;
      copy.hidden=busy||!(report?.proposed_source||report?.alternatives?.length);
      copy.disabled=Boolean(unsafe()||!proposal()?.proposed_source);
      copy.textContent=simple()?'Copy simplified Rulipop':report?.explore?'Copy selected Rulipop':'Copy complete Rulipop';
      if($('maintenanceExplore'))$('maintenanceExplore').disabled=Boolean(unsafe());
      if($('maintenanceWarning'))$('maintenanceWarning').hidden=!stale&&!state.dirty;
      for(const radio of body.querySelectorAll('[data-maintenance-choice]'))radio.disabled=Boolean(unsafe());
    }
    function renderProgress(job,explore){
      const groups=simple()?[['prepare','Preparing saved GOLD'],['unused','Unused Rule Detection'],['redundancy','Redundancy Reduction'],['merging','Rule Merging'],['final','Final GOLD verification']]:
        [['prepare','Preparing saved GOLD'],['generating','Generating conflict resolutions'],['resolving',explore?'Evaluating independent alternatives':'Evaluating safe resolutions'],...(!explore?[['checking','Checking the cumulative changes']]:[]),['final','Final GOLD verification']];
      const phase=job.phase==='cycle'?'unused':job.phase==='round'?'generating':job.phase;
      const active=Math.max(0,groups.findIndex(g=>g[0]===phase));
      const pct=job.progress_percent==null?null:Math.round(job.progress_percent);
      body.innerHTML='<section class="discovery-working rra-progress" role="status"><strong>'+name()+(job.iteration?' · '+(simple()?'Cycle ':'Pass ')+fmt(job.iteration):'')+'</strong>'+
        groups.map(([,label],i)=>'<div class="rra-stage '+(i<active?'rra-stage-done':i===active?'rra-stage-current':'')+'"><span>'+(i<active?'✓':i===active?'●':'○')+'</span> '+label+'</div>').join('')+
        '<div class="discovery-working-title"><strong>'+escape(job.message)+'</strong><span>'+(pct===null?'Working…':pct+'% of this stage')+'</span></div>'+
        '<div class="discovery-progress-track" role="progressbar" aria-label="Current maintenance stage" '+(pct===null?'':'aria-valuenow="'+pct+'"')+'><div class="discovery-progress-fill '+(pct===null?'discovery-progress-indeterminate':'')+'" '+(pct===null?'':'style="width:'+pct+'%"')+'></div></div>'+
        (pct===null?'':'<p>'+fmt(job.completed)+' / '+fmt(job.total)+'</p>')+'<p>No project files are modified.</p></section>';
      status.textContent=job.message;
    }
    function summary(items){
      return '<div class="discovery-summary rra-block-summary">'+items.map(([k,v])=>'<div><small>'+k+'</small><strong>'+fmt(v)+'</strong></div>').join('')+'</div>';
    }
    function table(head,rows){
      return '<div class="rsma-table"><table class="rra-impact-table"><thead><tr>'+head.map(k=>'<th scope="col">'+k+'</th>').join('')+'</tr></thead><tbody>'+
        rows.map(row=>'<tr>'+row.map(v=>'<td>'+escape(v)+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>';
    }
    function evidence(p){
      if(!p.steps.length)return '';
      const groups=new Map();
      for(const step of p.steps){
        if(!groups.has(step.kind))groups.set(step.kind,[]);
        groups.get(step.kind).push(step);
      }
      return [...groups].map(([kind,steps])=>'<details class="rra-technical"><summary>'+labels[kind]+' ('+fmt(steps.length)+')</summary>'+
        steps.map(s=>'<div class="rsma-step">'+(s.cycle?'Cycle '+fmt(s.cycle)+' · ':'')+
          (s.lines.length?'Line '+s.lines.join(', '):'New instruction')+
          (s.support!=null?' · '+fmt(s.support)+' trace applications':'')+
          s.originals.map(line=>'<pre>'+escape(line)+'</pre>').join('')+
          (s.rule?'<strong>Added at end</strong><pre>'+escape(s.rule)+'</pre>':'')+'</div>').join('')+'</details>').join('');
    }
    function impact(p){
      const i=p.impact;
      return summary([['Resolved conflicts',i.resolved],['CONFLICT → CORRECT',i.to_correct],['CONFLICT → INCORRECT',i.to_incorrect]])+
        '<p class="'+(i.adverse?'em-assistant-warning':'rra-small')+'">'+fmt(i.adverse)+' adversely affected GOLD entries · '+fmt(i.new_correct)+' newly exact · '+fmt(p.after.conflicts)+' remaining conflicts</p>'+
        assistantImpactTable(report.baseline,p.after,{heading:report.explore?'Verified alternative impact':'Verified resolution impact',
          regressions:i.risks?.regressions??0,primary:'CONFLICT',resolvedToIncorrect:i.to_incorrect,
          otherIncorrectRisk:(i.risks?.regressions??0)+(i.risks?.new_incorrect??0),
          coverageChanged:i.resolved>0||Boolean(i.risks?.lost_covered||i.risks?.new_incorrect),lostCoverage:Boolean(i.risks?.lost_covered)})+
        (i.changes.length?'<details class="rra-technical" '+(i.adverse?'open':'')+'><summary>Changed GOLD entries ('+fmt(i.changes.length)+')</summary>'+
          table(['Word','GOLD','Before','After','Effect'],i.changes.map(c=>[c.word+' · L'+c.entry,c.gold,c.before,c.after,
            c.risks.length?c.risks.map(k=>riskLabels[k]).join(', '):c.errors_after===0?'Exact':c.before==='CONFLICT'?'Resolved, still incorrect':c.errors_before>c.errors_after?'Fewer errors':'Changed']))+'</details>':'')+evidence(p);
    }
    function preview(){
      const area=$('maintenancePreview');
      if(!area)return;
      const p=proposal();
      area.hidden=!p?.proposed_source;
      area.open=false;
      area.querySelector('pre').textContent=p?.proposed_source||'';
      area.querySelector('summary').textContent=simple()?'Preview simplified Rulipop':'Preview complete Rulipop';
    }
    function render(){
      $('maintenanceNote').textContent=simple()?'Reduce rule set complexity while preserving each saved GOLD transcription and status.':'Resolve incompatible rule interactions while minimizing adverse effects.';
      $('maintenanceCyclesLabel').hidden=!simple();
      $('maintenanceBudgetLabel').hidden=$('maintenanceRiskLabel').hidden=simple();
      let html='<p id="maintenanceWarning" class="em-assistant-warning" hidden>Save pending edits. If the saved inputs have changed, analyze again before copying the full file.</p>';
      if(!report){
        html+=simple()?'<p>Check unused rules, test redundancy and merge compatible contexts. A rule with zero direct applications may prevent conflicts. Each removal must preserve GOLD outputs and statuses. Review the complete simplified Rulipop before replacing your file.</p>':'<p>Start with safe resolutions. If conflicts remain and no safe resolution is found, you can explore alternatives that require review.</p>'+explanation;
        body.innerHTML=html+'<p class="rra-small">No project files are modified.</p>';controls();return;
      }
      html+='<h3>Analysis completed · '+name()+'</h3>'+assistantTimeHTML(report);
      if(simple()){
        const count=k=>report.steps.filter(s=>s.kind===k).length;
        const b=report.baseline.maps,a=report.after.maps;
        html+=summary([['Unused rules',count('unused')],['Redundant rules',count('redundancy')],['Merge groups',count('merge')]])+
          '<h3>'+(a<b?'Active MAP rules · '+fmt(b)+' → '+fmt(a)+' ('+fmt(100*(b-a)/b)+'% reduction)':'No further simplifications found')+'</h3>'+
          '<p>All '+fmt(report.baseline.total)+' GOLD entries verified. No transcription or status changed.</p>'+
          assistantImpactTable(report.baseline,report.after,{heading:'Verified simplification impact',regressions:0,primary:'MAP rules',simplifying:true})+
          '<p class="rra-small">Supporting rules can prevent conflicts even with zero direct applications. Equivalence applies to saved GOLD only. Review the commented rules before using this set on new words.</p>'+evidence(report);
      }else{
        html+='<h3>'+(report.explore?'Exploratory alternatives ('+fmt(report.alternatives.length)+')':'Safe resolution results')+'</h3>'+explanation;
        if(report.conflicts?.length)html+='<details class="rra-technical"><summary>Original conflicts ('+fmt(report.conflicts.length)+')</summary>'+
          report.conflicts.map(c=>'<div class="rsma-step"><strong>'+escape(c.word)+'</strong> · GOLD line '+fmt(c.entry)+' · position '+fmt(c.position)+
            c.rules.map(r=>'<pre>'+fmt(r.line)+' · '+escape(r.text)+'</pre>').join('')+'</div>').join('')+'</details>';
        if(report.explore){
          html+=report.alternatives.map((p,i)=>'<section class="discovery-card"><label><input type="radio" name="maintenanceChoice" data-maintenance-choice="'+i+'"> Select alternative '+(i+1)+'</label>'+impact(p)+'</section>').join('')||'<p>No alternatives found within the risk and search limits.</p>';
        }else if(!report.baseline.conflicts)html+='<p>No conflicts found on saved GOLD.</p>';
        else if(report.can_explore)html+='<p>No safe solution was found among the candidates tested. '+fmt(report.after.conflicts)+' conflicts remain. Exploring may introduce adverse changes.</p><button id="maintenanceExplore" class="btn soft" type="button">Explore alternative solutions</button>';
        else html+=impact(report);
      }
      if(report.stop_reason.endsWith('_limit'))html+='<p class="em-assistant-warning">Search limit reached. More candidates may remain.</p>';
      else if(simple()&&report.stop_reason==='stable')html+='<p class="rra-small">No further equivalent reduction was found in the final cycle.</p>';
      html+='<details class="rra-technical" id="maintenancePreview" hidden><summary></summary><pre></pre></details>'+
        '<p class="rra-small">'+fmt(report.tested)+' candidates tested'+(simple()?' · '+fmt(report.cycles)+(report.cycles===1?' cycle':' cycles'):'')+' · No files changed.</p>';
      body.innerHTML=html;
      preview();controls();
    }
    async function verify(doCopy=false){
      if(!report||blocked()||state.dirty||state.busy||project!==(state.assistantProjectKey||state.projectPath))return;
      const expected=report,ticket=++revision,p=proposal(),edit=state.editRevision;
      checking=true;controls();
      try{
        const current=await api('/api/rules/unused/inputs');
        if(ticket!==revision||report!==expected||project!==(state.assistantProjectKey||state.projectPath)||state.editRevision!==edit||state.dirty||state.assistantLock||state.busy||state.savePromise)return;
        stale=!hashes.every(k=>typeof current[k]==='string'&&current[k]===expected.input_hashes[k]);
        if(stale){status.textContent='Saved inputs changed. Analyze again to preserve your edits.';return;}
        if(!doCopy){status.textContent='Saved inputs verified. No files changed.';return;}
        if(!p?.proposed_source||p!==proposal())return;
        if(expected.explore){
          const risks=p.impact.changes.filter(c=>c.risks.length).map(c=>c.word+' (L'+c.entry+'): '+c.risks.map(k=>riskLabels[k]).join(', ')).join('\n');
          if(!window.confirm('Copy alternative '+(selected+1)+'?\n\n'+risks+'\n\nSelect OK to confirm you reviewed and accept these adverse effects. Only the selected version will be copied.')){status.textContent='Copy cancelled.';return;}
        }
        await copyBriefText(p.proposed_source);
        if(ticket===revision)status.textContent='Complete Rulipop copied. Replace the entire file, save and Evaluate Rules.';
      }catch(err){if(ticket===revision){stale=!doCopy||stale;status.textContent='Could not verify or copy: '+readableError(err.message);}}
      finally{checking=false;controls();}
    }
    function restore(){
      report=retained.get(strategy.value)||null;selected=-1;stale=Boolean(report);
      status.textContent=report?'Checking saved inputs…':'Ready to analyze saved GOLD.';
      render();body.scrollTop=0;
      if(report&&!state.dirty)void verify();
    }
    async function analyze(explore){
      if(blocked()||state.dirty||state.busy||project!==(state.assistantProjectKey||state.projectPath))return;
      if(explore&&(!report?.can_explore||unsafe()))return;
      if(!startAnalysisLock('rsma'))return;
      // The partition-aware key is local to the UI; the server returns the Project.cfg path.
      const runProject=project,runProjectPath=state.projectPath,edit=state.editRevision;
      busy=true;cancel.disabled=false;jobId=null;selected=-1;
      let terminal=false;
      const options={strategy:strategy.value,explore,max_cycles:candidateBudget($('maintenanceCycles').value),
        max_candidates:explore?report.settings.max_candidates:candidateBudget($('maintenanceBudget').value),
        max_risk_words:Number($('maintenanceRisk').value),safe_job:explore?report.safe_job:null};
      controls();renderProgress({message:'Starting analysis…'},explore);body.scrollTop=0;
      try{
        let job=await api('/api/rules/maintenance/start',{method:'POST',body:JSON.stringify(options)});
        jobId=job.job_id;cancel.disabled=false;
        while(job.status==='running'){
          renderProgress(job,explore);
          await new Promise(resolve=>setTimeout(resolve,250));
          job=await api('/api/rules/discover/status');
          if(job.job_id!==jobId)throw new Error('Analysis replaced by another job.');
        }
        terminal=true;
        if(runProject!==(state.assistantProjectKey||state.projectPath)||runProjectPath!==state.projectPath)return;
        if(job.status==='cancelled'){status.textContent='Analysis cancelled. No files changed.';return;}
        const r=job.result;
        if(job.status!=='completed'||r?.maintenance_version!==1||r.project!==runProjectPath||r.strategy!==strategy.value||r.explore!==explore)throw new Error(job.error||'Invalid maintenance result.');
        report=r;retained.set(strategy.value,r);stale=state.dirty||edit!==state.editRevision;
        status.textContent=explore&&r.alternatives.length?'Review and select one alternative.':'Analysis complete. No files changed.';
      }catch(err){status.textContent='Analysis failed: '+readableError(err.message);}
      finally{
        busy=false;jobId=null;
        if(terminal)releaseAnalysisLock('rsma');else void reconcileAnalysisLock('rsma');
        render();body.scrollTop=0;
      }
    }
    state.maintenanceRefreshControls=controls;
    state.maintenanceSourceChanged=()=>{revision++;stale=Boolean(report);controls();};
    state.maintenanceSavedInputsChanged=()=>{
      const done=()=>{controls();if(dialog.open&&report&&!busy)void verify();};
      if(state.savePromise)state.savePromise.then(done,done);else queueMicrotask(done);
    };
    state.maintenanceProjectChanged=path=>{
      if(path===project)return;
      revision++;retained.clear();report=null;project=path;selected=-1;stale=false;
      if(dialog.open)dialog.close();
      body.replaceChildren();
    };
    $('openMaintenance').addEventListener('click',()=>{
      closeMenus();if(dialog.open){ui.raiseWindow();return;}
      if(blocked()||state.busy)return;
      state.maintenanceProjectChanged((state.assistantProjectKey||state.projectPath));
      ui.positionWindow();dialog.show();ui.raiseWindow();activeStrategy=strategy.value;restore();
    });
    function close(){if(busy||checking)return;ui.captureGeometry();dialog.close();}
    $('maintenanceClose').addEventListener('click',close);
    dialog.addEventListener('cancel',e=>{e.preventDefault();close();});
    dialog.addEventListener('keydown',e=>{if(e.key==='Escape'){e.preventDefault();e.stopPropagation();close();}});
    let activeStrategy=strategy.value;
    strategy.addEventListener('change',()=>{
      if(blocked()){strategy.value=activeStrategy;return;}
      activeStrategy=strategy.value;restore();
    });
    $('maintenanceClear').addEventListener('click',()=>{if(blocked())return;retained.delete(strategy.value);restore();status.textContent='Results cleared.';});
    $('maintenanceAnalyze').addEventListener('click',()=>analyze(false));
    $('maintenanceBudget').addEventListener('change',()=>{
      if(report?.can_explore&&candidateBudget($('maintenanceBudget').value)!==report.settings.max_candidates){
        retained.delete(strategy.value);restore();status.textContent='Search budget changed. Run safe resolution again.';
      }
    });
    body.addEventListener('click',e=>{if(e.target.id==='maintenanceExplore')void analyze(true);});
    body.addEventListener('change',e=>{
      if(unsafe()||!report?.explore||!e.target.checked)return;
      const i=Number(e.target.dataset.maintenanceChoice);
      if(!Number.isInteger(i)||!report.alternatives[i])return;
      selected=i;preview();controls();
    });
    copy.addEventListener('click',()=>{if(!unsafe()&&proposal()?.proposed_source)void verify(true);});
    cancel.addEventListener('click',async()=>{
      if(!busy)return;
      cancel.disabled=true;
      try{await api('/api/rules/discover/cancel',{method:'POST'});}
      catch(err){status.textContent=readableError(err.message);cancel.disabled=false;}
    });
    controls();
  }
  function setupLexicalAssistant(){
    const dialog=$('lexicalDialog'),body=$('lexicalBody'),status=$('lexicalStatus');
    const windowUI=setupFloatingAssistant(dialog,'sweetg2p.lea.window.v1');
    let report=null,project=null,busy=false,stale=false,scroll=0,selected=new Set(),copying=false,checking=false;
    const filter=$('lexicalFilter');
    const strategy=$('leaStrategy'),saved=new Map();
    let verified=null,serial=0,mode='discovery';
    const migration=()=>mode==='migration';
    function filters(){
      const labels=migration()?['Migration candidate','Needs manual review']:['Strong candidate','Possible candidate','Insufficient evidence','Rule-based solution','All analyzed words','Needs manual review'];
      filter.innerHTML=labels.map(x=>'<option>'+x+'</option>').join('');
      $('leaHint').textContent=migration()?'Review word-specific rules. Only confirmed migrations update both files.':'Compare unresolved words with saved GOLD and investigate rule-based solutions.';
      $('leaAdvanced').hidden=migration();
    }
    filters();
    function visible(){
      if(!report)return [];
      if(filter.value==='Needs manual review')return report.blocked;
      return report.candidates.concat(report.other).filter(c=>filter.value==='All analyzed words'||filter.value===c.level);
    }
    const selectable=c=>Boolean(c.entry&&['Strong candidate','Possible candidate','Migration candidate'].includes(c.level));
    function controls(){
      const locked=busy||copying||checking||Boolean(state.assistantLock), disabled=locked||stale||state.dirty;
      for(const id of ['lexicalAnalyze','lexicalClear','leaStrategy','leaBudget','lexicalFilter'])$(id).disabled=locked;
      $('lexicalClear').disabled=locked||!report;
      $('lexicalCopy').disabled=disabled||!verified||!selected.size;
      $('lexicalCopy').textContent=(migration()?'Apply verified migration':'Copy selected exceptions')+' ('+selected.size+')';
      $('lexicalSelect').disabled=disabled||!visible().some(selectable);
      $('lexicalDeselect').disabled=disabled||!selected.size;
      $('leaActions').hidden=!report||busy;
      body.querySelectorAll('[data-lexical-word]').forEach(el=>{el.disabled=disabled;el.checked=selected.has(el.dataset.lexicalWord);});
      $('lexicalSelectionCount').textContent=selected.size+' selected across filters';
    }
    state.lexicalRefreshControls=controls;
    function setBusy(v){busy=v;$('lexicalClose').disabled=v;$('lexicalCancel').hidden=!v;$('lexicalCancel').disabled=false;controls();}
    function invalidate(){serial++;verified=null;}
    function markStale(){
      // Retain reports for review, but invalidate all selections/authorizations.
      for(const entry of saved.values())entry.stale=Boolean(entry.report);
      invalidate();selected.clear();stale=Boolean(report);controls();impact();
      if(report){if($('lexicalWarning'))$('lexicalWarning').hidden=false;status.textContent='Results outdated. Analyze again.';}
    }
    state.lexicalSourceChanged=markStale;
    state.lexicalProjectChanged=path=>{
      if(project===path){markStale();return;}
      invalidate();saved.clear();if(dialog.open)dialog.close();report=null;selected.clear();scroll=0;stale=false;body.replaceChildren();project=path;controls();
    };
    strategy.addEventListener('change',()=>{
      if(busy||copying||checking||state.assistantLock||!['discovery','migration'].includes(strategy.value)){strategy.value=mode;return;}
      if(strategy.value===mode)return;
      saved.set(mode,{report,stale,filter:filter.value});
      mode=strategy.value;filters();invalidate();selected.clear();
      const prev=saved.get(mode);report=prev?.report||null;stale=Boolean(prev?.stale);
      if(prev)filter.value=prev.filter;
      render();body.scrollTop=0;status.textContent=report?(stale?'Results outdated. Analyze again before copying.':'Checking retained analysis…'):'Ready to analyze saved GOLD.';
      if(report&&!stale)void revalidateRetained();
    });
    function card(c){
      const label=escape(c.word),check=selectable(c)?'<input type="checkbox" data-lexical-word="'+label+'"> ':'';
      const peers=c.peers?'<p>Inferred correspondence <code>'+escape(c.pattern)+'</code> · GOLD '+escape(c.expected)+' · comparable output '+escape(c.typical)+'</p>'+
        '<p class="rra-small">EM mapping probability · inferred '+(c.em==null?'—':fmt(c.em*100)+'%')+' · comparable '+(c.typical_em==null?'—':fmt(c.typical_em*100)+'%')+'</p>'+
        '<details><summary>Comparable GOLD words ('+c.peers.length+')</summary>'+c.peers.map(x=>'<p>'+escape(x.join(' · '))+'</p>').join('')+'</details>':'';
      const attempts=(c.attempts||[]).map(x=>'<p>'+escape(x.tool)+' · <code>'+escape(x.change)+'</code> · '+x.gain+' newly exact · '+x.regressions+' regressions · '+(x.harmful?'adverse changes':'no measured harm')+'</p>').join('');
      return '<section class="discovery-card"><h3><label>'+check+label+' · '+escape(c.level||'Needs manual review')+'</label></h3>'+
        (c.rule?'<pre>'+escape(c.rule)+'</pre>':'')+(c.gold?'<p>GOLD <code>'+escape(c.gold)+'</code> '+(c.status?' · '+escape(c.status)+' · Output <code>'+escape(c.output||'—')+'</code>':'')+'</p>':'')+
        '<p>'+escape(c.reason)+'</p>'+peers+(attempts?'<details><summary>Tested rule examples</summary>'+attempts+'</details>':'')+
        (selectable(c)?'<pre>'+escape(c.entry)+'</pre>':'')+'</section>';
    }
    function impact(){
      const box=$('leaImpact');if(!box)return;
      box.innerHTML=verified?(report.baseline?assistantImpactTable(report.baseline,verified.after,{heading:'Verified selection impact',lexical:true,regressions:0,primary:migration()?'MAP rules':'CORRECT'}):'<p>Full metrics unavailable until GOLD is complete.</p>')+
        (migration()?'<p>All '+fmt(verified.verified)+' GOLD outputs and statuses preserved. Unseen words may differ.</p>'+
          [['Revised Rulipop','rules'],['Revised lexical exceptions','exceptions']].map(([name,k])=>'<details><summary>'+name+'</summary><pre style="max-height:240px;overflow:auto">'+escape(verified[k])+'</pre></details>').join(''):'<p>Append copied TSV lines to lexical exceptions, save and Evaluate Rules.</p>'):'';
    }
    function render(){
      if(!report){body.innerHTML='<p>Ready to analyze saved GOLD.</p>';controls();return;}
      const items=visible(),all=report.candidates.concat(report.other);
      const stats=Array.from(filter.options).map(o=>escape(o.value)+' ('+(o.value==='Needs manual review'?report.blocked.length:o.value==='All analyzed words'?all.length:all.filter(x=>x.level===o.value).length)+')').join(' · ');
      body.innerHTML='<p id="lexicalWarning" class="em-assistant-warning" '+(stale?'':'hidden')+'>Results outdated. Analyze again.</p><h3>Analysis completed · '+escape(strategy.selectedOptions[0].textContent)+'</h3>'+assistantTimeHTML(report)+
        '<p>'+stats+'</p>'+(migration()?'<p>Only rules restricted to one complete spelling are eligible. Verify the selection before applying.</p>':'<p class="rra-small">'+escape(report.search_summary.join(' · '))+' · '+(report.em_available?'Current EM mappings':'EM unavailable or outdated')+'. '+(report.valid_gold?'Search is bounded. Missing solutions do not prove irregularity.':'Incomplete or invalid GOLD. Rule searches skipped.')+'</p>')+
        '<div id="leaImpact"></div>'+(items.map(card).join('')||'<p>No entries in this filter. Review the other categories under Show.</p>');
      impact();controls();
    }
    const request=confirmation=>api('/api/exceptions/selection',{method:'POST',body:JSON.stringify({strategy:mode,token:report.token,words:Array.from(selected),confirmation})});
    async function review(){
      invalidate();const id=serial;controls();impact();
      if(!selected.size){status.textContent='Selection cleared.';return;}
      status.textContent='Verifying selection against saved GOLD…';
      try{
        const result=await request();
        if(id!==serial||stale||state.dirty)return;
        verified=result;impact();controls();status.textContent='Selection verified. Review the impact above.';
      }catch(e){if(id===serial)status.textContent=e.message;}
    }
    function progress(job){const percent=job.progress_percent,measured=typeof percent==='number';body.innerHTML=`<p><strong>${escape(job.message||'Preparing analysis…')}</strong></p><div class="discovery-progress-track" role="progressbar" aria-label="Lexical exception analysis progress" aria-valuemin="0" aria-valuemax="100" ${measured?`aria-valuenow="${percent}"`:''}><div class="discovery-progress-fill ${measured?'':'indeterminate'}" style="width:${measured?percent:35}%"></div></div><p>${fmt(job.completed||0)} / ${fmt(job.total||0)} in this stage</p><p>Read-only analysis. No project files changed.</p>`;}
    async function revalidateRetained(){
      if(!report||stale||checking)return;
      if(state.dirty){markStale();return;}
      const expected=report,p=project,rev=state.editRevision;
      const stillCurrent=()=>report===expected&&project===p&&(state.assistantProjectKey||state.projectPath)===p&&state.editRevision===rev&&!state.dirty&&!stale;
      checking=true;controls();status.textContent='Checking retained analysis against saved inputs…';
      try{
        const hashes=await api('/api/exceptions/inputs');
        if(!stillCurrent())return;
        if(!expected.input_hashes||Object.keys(expected.input_hashes).length===0||Object.keys(expected.input_hashes).some(k=>hashes[k]!==expected.input_hashes[k])){markStale();return;}
        status.textContent='Previous analysis retained · Saved inputs unchanged.';
      }catch(err){if(stillCurrent()){markStale();status.textContent='Could not verify retained results. Analyze again.';}}
      finally{checking=false;controls();}
    }
    $('openLexicalAssistant').addEventListener('click',()=>{
      closeMenus();if(dialog.open){windowUI.raiseWindow();return;}if(state.assistantLock||state.busy)return;
      if(project!==(state.assistantProjectKey||state.projectPath))state.lexicalProjectChanged((state.assistantProjectKey||state.projectPath));
      if(report&&state.dirty)markStale();
      // Disable selection until a lightweight input hash check has completed.
      render();status.textContent=report?(stale?'Results outdated. Analyze again before copying.':'Checking retained analysis against saved inputs…'):'Ready to analyze saved GOLD.';
      windowUI.positionWindow();dialog.show();windowUI.raiseWindow();body.scrollTop=scroll;
      if(report&&!stale)void revalidateRetained();
    });
    function closeWindow(){if(busy||copying)return;scroll=body.scrollTop;windowUI.captureGeometry();dialog.close();}
    $('lexicalClose').addEventListener('click',closeWindow);dialog.addEventListener('cancel',e=>{e.preventDefault();closeWindow();});dialog.addEventListener('keydown',e=>{if(e.key==='Escape'){e.preventDefault();e.stopPropagation();closeWindow();}});
    $('lexicalClear').addEventListener('click',()=>{if(busy||copying||checking||state.assistantLock)return;invalidate();saved.delete(mode);report=null;selected.clear();scroll=0;stale=false;render();body.scrollTop=0;status.textContent='Results cleared.';});
    filter.addEventListener('change',()=>{render();body.scrollTop=0;});
    body.addEventListener('change',e=>{const el=e.target.closest('[data-lexical-word]');if(!el||busy||stale||copying||checking||state.dirty||state.assistantLock)return;if(el.checked)selected.add(el.dataset.lexicalWord);else selected.delete(el.dataset.lexicalWord);void review();});
    $('lexicalSelect').addEventListener('click',()=>{if(busy||stale||copying||checking||state.dirty||state.assistantLock)return;visible().filter(selectable).forEach(c=>selected.add(c.word));void review();});
    $('lexicalDeselect').addEventListener('click',()=>{if(busy||stale||copying||checking||state.dirty||state.assistantLock)return;selected.clear();void review();});
    $('lexicalAnalyze').addEventListener('click',async()=>{
      if(busy||copying||checking||state.assistantLock||state.busy)return;if(state.dirty){status.textContent='Save edited files before analysis.';return;}
      if(!startAnalysisLock('lea')){status.textContent='Finish the current operation before analyzing.';return;}
      const runProject=(state.assistantProjectKey||state.projectPath),revision=state.editRevision;let terminal=false;invalidate();setBusy(true);progress({message:'Starting lexical exception analysis…'});body.scrollTop=0;
      try{let job=await api('/api/exceptions/analysis/start?strategy='+mode+'&budget='+$('leaBudget').value,{method:'POST'});const id=job.job_id;
        while(job.status==='running'){progress(job);await new Promise(r=>setTimeout(r,250));job=await api('/api/rules/discover/status');if(job.job_id!==id)throw new Error('Analysis replaced by another job.');}
        terminal=true;if(runProject!==(state.assistantProjectKey||state.projectPath))return;
        if(job.status==='completed'&&job.result?.lexical_version===1&&job.result.strategy===mode){report=job.result;filters();selected.clear();scroll=0;stale=state.dirty||state.editRevision!==revision;status.textContent=stale?'Results outdated. Analyze again.':'Analysis complete. No project files changed.';}
        else if(job.status==='cancelled'){stale=Boolean(report);status.textContent='Analysis cancelled.';}else throw new Error(job.error||'Analysis failed.');
      }catch(err){stale=Boolean(report);status.textContent='Analysis failed: '+readableError(err.message);}finally{if(terminal)releaseAnalysisLock('lea');else void reconcileAnalysisLock('lea');setBusy(false);render();body.scrollTop=0;}
    });
    $('lexicalCancel').addEventListener('click',async()=>{if(!busy)return;$('lexicalCancel').disabled=true;try{await api('/api/rules/discover/cancel',{method:'POST'});}catch(err){status.textContent='Cancellation failed: '+readableError(err.message);$('lexicalCancel').disabled=false;}});
    $('lexicalCopy').addEventListener('click',async()=>{
      if(!verified||stale||busy||copying||checking||state.dirty||state.assistantLock)return;
      const applying=migration(),snapshot=verified;
      if(applying&&!window.confirm('Migrate '+selected.size+' rules? SweetG2P will back up both files, comment the selected rules and add the verified exceptions. Review both previews before proceeding.'))return;
      if(!startAnalysisLock('lea')){status.textContent='Finish pending edits first.';return;}
      copying=true;controls();let committed=false;
      try{
        const result=await request(applying?snapshot.confirmation:undefined);
        if(applying){
          committed=true;markStale();render();
          await reloadProject(false);
          status.textContent='Migration complete. Run Evaluate Rules. Backup folder: '+result.backup;
        }else if(snapshot===verified&&!state.dirty&&!stale){
          await copyBriefText(result.additions);
          status.textContent='Copied '+selected.size+' exceptions. Append, save and Evaluate Rules.';
        }
      }catch(e){
        markStale();
        status.textContent=(committed?'Files saved. Reload the project. ':applying?'Check both files before continuing. ':'')+e.message;
      }finally{copying=false;releaseAnalysisLock('lea');controls();}
    });
  }
  // 066DI: one cumulative, read-only discovery sequence.
  function setupRuleDiscovery(){
    const dialog=$('ruleDiscoveryDialog'),body=$('ruleDiscoveryBody'),status=$('ruleDiscoveryStatus');
    const {positionWindow,captureGeometry,raiseWindow}=setupFloatingAssistant(dialog,'sweetg2p.rda.window.v1');
    const hashKeys=['rules','corpus','graphemes','phonemes','exceptions','g2p_cfg','project_cfg'];
    const storageKeys={safe:'sweetg2p.rda.safe.results.v1',exploratory:'sweetg2p.rda.exploratory.results.v1'};
    const retainedByMode={safe:new Map(),exploratory:new Map()};
    let mode='safe',selected=-1;
    const retained=()=>retainedByMode[mode],strategyName=()=>mode==='safe'?'Safe Discovery':'Exploratory Discovery';
    const names={standard:'Standard',extended:'Extended',phoneme:'Phoneme Error Reduction',multi:'Multi-Rule'};
    const matches=(a,b)=>Boolean(a&&b&&hashKeys.every(k=>typeof a[k]==='string'&&a[k]===b[k]));
    const isSafeReport=r=>Boolean(r?.safe_discovery_version===1&&r.search?.mode==='safe'&&Array.isArray(r.steps)&&Array.isArray(r.passes)&&r.baseline&&r.final&&r.paired&&matches(r.input_hashes,r.input_hashes)&&Number.isInteger(r.accepted_rules)&&r.accepted_rules>=0&&r.steps.every(s=>Array.isArray(s.rules)&&[1,2].includes(s.rules.length)&&s.rules.every(rule=>typeof rule==='string'&&!/[\r\n]/.test(rule)))&&r.steps.reduce((n,s)=>n+s.rules.length,0)===r.accepted_rules);
    const isExploreReport=r=>Boolean(r?.exploratory_discovery_version===1&&r.search?.mode==='exploratory'&&r.baseline&&matches(r.input_hashes,r.input_hashes)&&typeof r.rules_active_sha==='string'&&Array.isArray(r.proposals)&&r.proposals.length<=3&&r.proposals.every(p=>typeof p.rule==='string'&&p.rule.length>0&&!/[\r\n]/.test(p.rule)&&p.impact?.adverse_words>0&&Array.isArray(p.impact.risk_examples)&&Array.isArray(p.impact.benefit_examples)&&p.probe));
    const safetyPolicyVersion=2;
    const currentPolicy=r=>r?.safety_policy_version===safetyPolicyVersion;
    const policyWarning='RDA safety criteria changed. Run Analyze rules again before copying.';
    const isReport=r=>currentPolicy(r)&&(mode==='safe'?isSafeReport(r):isExploreReport(r));
    let report=null,project=null,busy=false,checking=false,copying=false,previous=false,token=0,changedDuringRun=false,scroll=0,storageNote='';
    let pendingCheck=false,queuedCheck=false,staleReason='',checkMessage='';
    const canCheck=()=>Boolean(dialog.open&&report&&currentPolicy(report)&&!busy&&!checking&&!copying&&!state.dirty&&!state.busy&&!state.assistantLock&&project===(state.assistantProjectKey||state.projectPath));
    const available=()=>Boolean(mode==='safe'?report?.accepted_rules:report?.proposals?.length);
    const selectionReady=()=>mode==='safe'||(selected>=0&&selected<report?.proposals?.length);
    const reportStores=Object.fromEntries(Object.keys(storageKeys).map(m=>[m,assistantReportStore(storageKeys[m],retainedByMode[m],m==='safe'?isSafeReport:isExploreReport)]));
    function persist(){
      const expected=report,p=project,m=mode,result=reportStores[m].save(p);
      if(typeof result==='string'){storageNote=result;return;}
      return result.then(note=>{if(report===expected&&project===p&&mode===m)storageNote=note;});
    }
    function remember(){if(!project||!report)return;retained().delete(project);retained().set(project,{report,scroll});while(retained().size>3)retained().delete(retained().keys().next().value);return persist();}
    function controls(){
      const blocked=busy||checking||copying||Boolean(state.assistantLock),oldPolicy=Boolean(report&&!currentPolicy(report));
      $('ruleDiscoverySettings').querySelectorAll('select,input').forEach(el=>el.disabled=blocked);
      $('ruleDiscoveryClearResults').disabled=blocked||!report;
      $('ruleDiscoveryClose').disabled=busy||checking||copying;
      $('ruleDiscoveryAnalyze').disabled=blocked||state.dirty||state.busy;
      $('ruleDiscoveryCancel').hidden=!busy;
      $('ruleDiscoveryCopy').hidden=busy||!available();
      $('ruleDiscoveryCopy').disabled=blocked||oldPolicy||previous||pendingCheck||state.dirty||state.busy||!available()||!selectionReady();
      $('ruleDiscoveryCopy').textContent=mode==='safe'?(available()?'Copy verified rules ('+fmt(report.accepted_rules)+')':'Copy verified rules'):'Copy selected rule';
      const warning=$('safeDiscoveryWarning');if(warning)warning.hidden=!oldPolicy&&!previous&&!checking;
      const text=$('safeDiscoveryWarningText');if(text)text.textContent=oldPolicy?policyWarning:state.dirty?'Unsaved changes. Save your edits to check whether these results are still valid.':checking?(checkMessage||'Checking saved inputs automatically…'):pendingCheck?'Waiting to check saved inputs automatically…':staleReason||'These results refer to an earlier analysis. Run Analyze rules again for current proposals.';
      const heading=$('safeDiscoveryHeading');if(heading)heading.textContent=(previous||oldPolicy?'Previous analysis · ':'Analysis completed · ')+strategyName();
      if(mode==='exploratory'){body.querySelectorAll('[data-explore-choice]').forEach(el=>{el.checked=Number(el.dataset.exploreChoice)===selected;el.disabled=blocked||oldPolicy||previous||state.dirty||state.busy;});}
      scheduleCheck();
    }
    function scheduleCheck(){
      if(!pendingCheck||queuedCheck||!canCheck())return;
      queuedCheck=true;
      queueMicrotask(()=>{queuedCheck=false;if(pendingCheck&&canCheck())void revalidate();});
    }
    function requestCheck(){if(!report)return;previous=true;if(!currentPolicy(report)){pendingCheck=false;staleReason=policyWarning;status.textContent=policyWarning;controls();return;}pendingCheck=true;controls();}
    state.discoveryRefreshControls=controls;
    function invalidate(){++token;checking=false;pendingCheck=false;previous=Boolean(report);staleReason='';checkMessage='';controls();}
    state.discoverySourceChanged=()=>{
      if(busy)changedDuringRun=true;
      if(report){invalidate();if(!busy){if(dialog.open)status.textContent=state.dirty?'Save your changes to continue.':'Checking saved inputs automatically…';requestCheck();}}
      else controls();
    };
    state.discoverySavedInputsChanged=()=>{if(report&&!busy)requestCheck();else controls();};
    state.discoveryProjectChanged=path=>{
      if(dialog.open){scroll=body.scrollTop;captureGeometry();dialog.close();}
      invalidate();remember();project=path;
      selected=-1;storageNote='';const saved=retained().get(path);report=saved?.report||null;scroll=saved?.scroll||0;previous=Boolean(report);
      busy=false;copying=false;body.replaceChildren();controls();
    };
    async function revalidate(){
      if(!canCheck())return false;
      const expected=report,p=project,revision=state.editRevision,check=++token;
      const current=()=>check===token&&report===expected&&project===p&&(state.assistantProjectKey||state.projectPath)===p&&revision===state.editRevision&&!state.dirty&&!state.assistantLock;
      pendingCheck=false;checking=true;previous=true;checkMessage='Checking saved inputs automatically…';controls();status.textContent=checkMessage;
      function rejected(reason,detail){staleReason=reason;status.textContent=detail||reason;return false;}
      try{
        const hashes=await api('/api/rules/unused/inputs');if(!current())return false;
        if(matches(hashes,expected.input_hashes)){
          previous=false;staleReason='';status.textContent='Retained analysis is current. No files changed.'+storageNote;return true;
        }
        if(!hashKeys.every(k=>k==='rules'||hashes[k]===expected.input_hashes[k])){
          return rejected('Saved project inputs changed. These results refer to earlier inputs. Run Analyze rules again.','Other saved inputs changed. Analyze rules again.');
        }
        checkMessage='Checking retained rules against saved inputs (no new discovery)…';status.textContent=checkMessage;controls();
        const verified=await api(mode==='safe'?'/api/rules/discover/recheck':'/api/rules/discover/exploratory/recheck',{method:'POST',body:JSON.stringify(mode==='safe'?{project:state.projectPath,report:expected}:{project:state.projectPath,input_hashes:expected.input_hashes,rules_active_sha:expected.rules_active_sha,safety_policy_version:expected.safety_policy_version})});
        if(!current())return false;
        if(!currentPolicy(verified)||!matches(verified.input_hashes,hashes)||typeof verified.rules_active_sha!=='string'||!['comments','sequence','unchanged'].includes(verified.verification)){
          return rejected('Saved inputs changed during verification. Close and reopen the assistant to check again.');
        }
        report={...expected,input_hashes:verified.input_hashes,rules_sha:verified.input_hashes.rules,rules_active_sha:verified.rules_active_sha};
        previous=false;staleReason='';scroll=body.scrollTop;remember();
        status.textContent=(verified.verification==='sequence'?'Retained sequence reverified on GOLD. No new discovery.':verified.verification==='comments'?'Only comments or blank lines changed. Verified rules remain valid.':'Retained analysis is current.')+' No files changed.'+storageNote;
        return true;
      }
      catch(err){
        if(!current())return false;
        const detail=readableError(err.message);
        if(detail.includes('RDA safety criteria changed'))return rejected(policyWarning);
        if(detail.includes('Active Rulipop instructions changed')){
          return rejected('Active Rulipop instructions changed. These results belong to the previous rule set. Run Analyze rules again.','Active Rulipop instructions changed. Analyze rules again.');
        }
        if(detail.includes('Other saved project inputs changed')){
          return rejected('Saved project inputs changed. These results refer to earlier inputs. Run Analyze rules again.',detail);
        }
        if(err.status===409&&detail.includes('retained sequence')){
          return rejected('The retained sequence is no longer verified on saved GOLD. Run Analyze rules again.',detail);
        }
        if(err.status===404)return rejected('The verification service is unavailable. Restart the SweetG2P server, then reopen this assistant.',detail);
        return rejected('Could not verify the retained results. Close and reopen the assistant to retry.',detail);
      }
      finally{if(check===token){checking=false;if(previous&&state.assistantLock)pendingCheck=true;controls();}}
    }
    function syncSettings(){
      const explore=mode==='exploratory';
      $('discoveryMode').value=mode;$('discoverySafeBudget').hidden=explore;$('discoveryRiskBudget').hidden=!explore;
      $('discoveryStrategyNote').textContent=explore?'Investigate one new rule with measured adverse changes and a bounded safe continuation. Best used when Safe Discovery stalls.':'Discover new rules and verify their cumulative impact on saved GOLD, without measured adverse changes.';
      $('discoveryAdvancedNote').textContent=explore?'Numeric budgets apply to extended and phoneme passes; Standard uses up to 130 hypotheses. All generated hypotheses also removes the Standard testing limit. Up to three alternatives are probed with 130 candidates per extended pass and up to 12 full continuation audits per alternative. Risk counts distinct affected GOLD entries. Only one risky rule may be copied. Single-word contexts may overfit GOLD.':'Numeric budgets apply to extended, phoneme and pair passes; Standard uses up to 130 candidates. All generated hypotheses also removes the Standard testing limit. Pairs count as two rules and are never split. Until no safe rule is found removes only the accepted-rule limit; configured search limits still apply and analysis may take much longer. Single-word contexts may overfit GOLD.';
    }
    function settings(){const limit=$('discoveryMaxSteps').value;return {mode,max_steps:mode==='safe'?(limit==='unlimited'?null:Number(limit)):10,max_candidates:candidateBudget($('discoveryMaxCandidates').value),max_grapheme:Number($('discoveryMaxGrapheme').value),max_phoneme:Number($('discoveryMaxPhoneme').value),max_context:Number($('discoveryMaxContext').value),include_singletons:$('discoverySingletons').checked,...(mode==='exploratory'?{max_risk_words:Number($('discoveryMaxRisk').value)}:{})};}
    function showExploreProgress(job){
      const raw=job.explore_stage||'prepare',phase=job.phase||'preparing';
      const stage=raw==='search'?(phase==='testing'||phase==='ranking'?2:1):raw==='audit'?3:raw==='probe'?4:raw==='final'||raw==='finished'?5:0;
      const stages=['Preparing current rule set','Generating hypotheses','Evaluating candidates','Auditing benefits and risks','Probing safe continuations','Final GOLD verification'];
      const total=Number(job.total||0),done=Number(job.completed||0),measured=total>0&&(phase==='testing'||raw==='audit'||raw==='final'),value=measured?Math.max(0,Math.min(100,Math.round(100*done/total))):null;
      const rows=stages.map((label,i)=>'<div class="rra-stage '+(i<stage?'rra-stage-done':i===stage?'rra-stage-current':'')+'"><span>'+(i<stage?'✓':i===stage?'●':'○')+'</span> '+label+'</div>').join('');
      body.innerHTML='<section class="discovery-working rra-progress" role="status"><strong>Analysis in progress · Exploratory Discovery</strong>'+rows
        +'<div class="discovery-working-title"><strong>'+escape(job.message||'Preparing exploratory analysis…')+'</strong><span>'+(value===null?'Working…':value+'% of this stage')+'</span></div>'
        +'<div class="discovery-progress-track" role="progressbar" aria-label="Current exploratory stage" aria-valuemin="0" aria-valuemax="100" '+(value===null?'':'aria-valuenow="'+value+'"')+'><div class="discovery-progress-fill '+(value===null?'discovery-progress-indeterminate':'')+'" '+(value===null?'':'style="width:'+value+'%"')+'></div></div>'
        +(measured?'<p>'+fmt(done)+' / '+fmt(total)+(phase==='testing'?' candidates tested in this pass':' alternatives audited')+'</p>':'')
        +(raw==='probe'?'<p>Alternative '+fmt(job.explore_branch)+' / '+fmt(job.explore_branches)+' · bounded safe continuation</p>':raw==='search'?'<p>'+escape(names[job.discovery_mode]||'Searching')+'</p>':'')
        +'<p>No project files are modified.</p></section>';
      status.textContent=job.message||'Analyzing saved GOLD…';
    }
    function showProgress(job){
      if(mode==='exploratory'){showExploreProgress(job);return;}
      const phase=job.phase||'preparing',final=['safe_final','safe_finished'].includes(phase);
      const stage=final?4:phase==='verifying'?3:['testing','ranking'].includes(phase)?2:phase==='generating'?1:0;
      const stages=['Preparing current rule set','Generating hypotheses','Evaluating candidates','Verifying next addition','Final GOLD verification'];
      const total=Number(job.total||0),done=Number(job.completed||0),measured=phase==='testing'&&total>0;
      const value=measured?Math.max(0,Math.min(100,Math.round(100*done/total))):null;
      const accepted=Number(job.accepted_rules||0),budget=Object.hasOwn(job,'max_steps')?job.max_steps:settings().max_steps;
      const method=job.discovery_mode&&!final?names[job.discovery_mode]||job.discovery_mode:'';
      const stageRows=stages.map((label,i)=>{const skipped=final&&((!job.discovery_mode&&i>0&&i<4)||(accepted===0&&i===3));const finished=!skipped&&(i<stage||phase==='safe_finished');return '<div class="rra-stage '+(finished?'rra-stage-done':i===stage?'rra-stage-current':'')+'"><span>'+(skipped?'–':finished?'✓':i===stage?'●':'○')+'</span> '+label+(skipped?' (not required)':'')+'</div>';}).join('');
      body.innerHTML='<section class="discovery-working rra-progress" role="status"><strong>Analysis in progress</strong>'+stageRows
        +'<div class="discovery-working-title"><strong>'+escape(final?'Verifying the complete sequence on GOLD…':job.message||'Reading saved GOLD…')+'</strong><span>'+(value===null?'Working…':value+'% of this stage')+'</span></div>'
        +'<div class="discovery-progress-track" role="progressbar" aria-label="Current discovery stage" aria-valuemin="0" aria-valuemax="100" '+(value===null?'':'aria-valuenow="'+value+'"')+'><div class="discovery-progress-fill '+(value===null?'discovery-progress-indeterminate':'')+'" '+(value===null?'':'style="width:'+value+'%"')+'></div></div>'
        +'<p>'+(measured?fmt(done)+' / '+fmt(total)+' '+(job.discovery_mode==='multi'?'candidate pairs':'candidate rules')+' tested in this pass':'Working on this stage. Analysis is not complete yet.')+'</p>'
        +'<p>'+fmt(accepted)+(budget===null?' rules accepted in simulation · Until no safe rule is found':' / '+fmt(budget)+' rules accepted in simulation')+(method?' · '+escape(method):'')+(!final&&typeof job.exact_so_far==='number'?' · '+fmt(job.exact_so_far)+' exact words':'')+'</p>'
        +(final?'':'<p class="rra-small">Search stages repeat after each accepted addition or when the next internal algorithm is needed.</p>')+'<p>No project files are modified.</p></section>';
      status.textContent=job.message||'Analyzing saved GOLD…';
    }
    const pct=(n,d)=>d>0?(100*n/d).toFixed(2)+'%':'—';
    function impact(r){
      return assistantImpactTable(r.baseline,r.final,{heading:'Verified sequence impact',mapsBefore:r.map_rules_before,
        mapsAfter:r.map_rules_after,paired:r.paired,regressions:0,primary:'CORRECT'})+
        '<p class="rra-small">No regressions, newly incorrect words, lost coverage, worsened covered words or new conflicts were allowed. No guarantee for unseen words.</p>';
    }
    function stopSummary(r){
      const finalStep=r.passes.at(-1)?.step,last=r.passes.filter(p=>p.step===finalStep);
      const generated=last.reduce((n,p)=>n+p.generated,0),tested=last.reduce((n,p)=>n+p.tested,0),limited=last.some(p=>p.tested<p.generated);
      switch(r.stop_reason){
        case 'all_exact':return ['All GOLD words are exact','Every saved GOLD word is now exact in the simulation.'];
        case 'step_limit':return ['Accepted-rule limit reached','The rule budget has been reached. Increase the limit or evaluate the verified sequence and analyze again.'];
        case 'pair_budget':return ['Remaining rule budget is too small for a pair','One rule slot remains, but a jointly verified pair requires two. Increase the limit or evaluate the sequence and analyze again.'];
        case 'no_safe_candidate':return [limited?'Candidate limits reached':'Search exhausted within configured strategies','No further strictly safe addition was found in the final search round. '+fmt(tested)+' of '+fmt(generated)+' generated hypotheses tested in that round. '+(limited?'Increase the candidate budget or choose All generated hypotheses to evaluate the remaining generated hypotheses.':'All generated hypotheses for that round were tested.')+' This is a bounded search, not proof that no other rule can improve the system.'];
        default:return ['Search stopped','Review the technical search details before running another analysis.'];
      }
    }
    const warningMarkup=()=>'<p id="safeDiscoveryWarning" class="em-assistant-warning" role="status" '+(previous||checking?'':'hidden')+'><span id="safeDiscoveryWarningText"></span></p><h3 id="safeDiscoveryHeading">Analysis completed · '+strategyName()+'</h3>'+assistantTimeHTML(report);
    function exploreImpact(i){
      const maps=report.map_rules_before;
      return assistantImpactTable(i.baseline,i.final,{heading:'Verified rule impact',mapsBefore:maps,
        mapsAfter:Number.isSafeInteger(maps)?maps+1:null,paired:i.paired,regressions:i.regressions,
        primary:'CORRECT',lostCoverage:Boolean(i.lost_covered)});
    }
    const riskNames={regressions:'Previously exact word regressed',new_incorrect:'Newly covered but incorrect',lost_covered:'Coverage lost',phoneme_worsened:'More phoneme errors',new_conflicts:'New conflict',new_exact:'New exact word',new_coverage:'New coverage',phoneme_improved:'Fewer phoneme errors'};
    function evidenceRows(rows){
      if(!rows.length)return '<p class="rra-small">None.</p>';
      return '<div class="discovery-example-scroll"><table class="discovery-examples rda-explore-evidence"><thead><tr><th>Word</th><th>GOLD</th><th>Before</th><th>After</th><th>Change</th></tr></thead><tbody>'+rows.map(row=>'<tr><td>'+escape(row.word)+'</td><td>'+escape(row.gold)+'</td><td>'+escape(row.before)+'</td><td>'+escape(row.after)+'</td><td>'+escape([...row.risks,...row.benefits].map(k=>riskNames[k]||k).join('; ')+(row.errors_before!=null&&row.errors_after!=null?' · '+row.errors_before+' → '+row.errors_after+' errors':''))+'</td></tr>').join('')+'</tbody></table></div>';
    }
    // Display the unique GOLD entry count, not the sum of overlapping categories.
    // Older reports retain a bounded sample but may not contain the exact positive total.
    function exploreEvidence(label,rows,total){
      const known=Number.isInteger(total)&&total>=rows.length;
      const capped=!known&&rows.length>=30;
      const count=known?fmt(total):fmt(rows.length)+(capped?'+':'');
      const note=known&&total>rows.length?'Showing '+fmt(rows.length)+' of '+fmt(total)+' GOLD entries.':capped?'Showing '+fmt(rows.length)+' examples; the total is not recorded in this report.':'';
      return '<details open><summary>'+label+' ('+count+')</summary>'+evidenceRows(rows)+(note?'<p class="rra-small">'+note+'</p>':'')+'</details>';
    }
    function renderExplore(){
      const r=report;
      const counters=[['Hypotheses generated',r.generated],['Hypotheses tested',r.tested],['Risk-audited candidates',r.audited],['Exploratory alternatives',r.proposals.length]];
      const cards=r.proposals.map((p,index)=>{
        const i=p.impact,f=p.probe,b=i.baseline;
        const probe=f.outcome==='seed_dependent'?'A safe continuation was found that is not a safe improvement without this exploratory rule.':f.outcome==='also_safe_without_seed'?'A safe continuation was found, but it is also safe without this exploratory rule. Prefer Safe Discovery.':'No safe single-rule continuation was found within the small probe budget; this does not rule out later improvements.';
        const continuation='<div class="rda-explore-probe"><h4>Safe continuation probe</h4><p>'+probe+'</p>'+(f.rule?'<pre>'+escape(f.rule)+'</pre><p class="rra-small">After this exploratory rule, the continuation adds '+fmt(f.gain)+' exact words ('+fmt(f.recovered_regressions)+' recover earlier regressions; '+fmt(f.additional_original_errors_fixed)+' fix additional originally non-exact entries) and reduces '+fmt(f.phoneme_errors_reduced)+' phoneme errors. Combined accuracy: '+pct(f.combined.final.correct,b.total)+'; '+fmt(f.combined.adverse_words)+' adversely changed GOLD entries relative to the original rules. This continuation is not copied.</p>':'')+'<p class="rra-small">'+fmt(f.tested)+' follow-up hypotheses tested; '+fmt(f.audited)+' fully audited. Bounded single-rule search.</p></div>';
        return '<section class="discovery-card rra-proposal rda-explore-card"><label class="rda-explore-choice"><input type="radio" name="rdaExploratoryChoice" data-explore-choice="'+index+'"> <strong>Select alternative '+fmt(index+1)+'</strong></label><pre>'+escape(p.rule)+'</pre>'
          +'<div class="rra-benefit"><p><strong>Potential benefit</strong></p><p class="rra-small">'+fmt(i.new_exact)+' newly exact · '+fmt(i.new_coverage)+' newly covered · '+fmt(i.phoneme_improved)+' with fewer phoneme errors</p></div>'
          +'<div class="rda-explore-risk"><strong>'+fmt(i.adverse_words)+' adversely affected GOLD entries</strong><p class="rra-small">'+fmt(i.regressions)+' regressions · '+fmt(i.new_incorrect)+' newly incorrect · '+fmt(i.lost_covered)+' lost coverage · '+fmt(i.phoneme_worsened)+' worsened phoneme quality · '+fmt(i.new_conflicts)+' new conflicts. Categories can overlap.</p></div>'
          +exploreImpact(i)+exploreEvidence('Adverse GOLD evidence',i.risk_examples,i.adverse_words)+exploreEvidence('Beneficial GOLD evidence',i.benefit_examples,i.beneficial_words)+'<p class="rra-small">'+fmt(p.support_words)+' alignment hints.</p>'
          +continuation+'</section>';
      }).join('');
      const passes=r.passes.map(p=>'<tr><td>'+escape(names[p.mode]||p.mode)+'</td><td>'+fmt(p.generated)+'</td><td>'+fmt(p.tested)+'</td></tr>').join('');
      body.innerHTML=warningMarkup()+'<div class="discovery-summary rra-block-summary rda-safe-summary">'+counters.map(([k,v])=>'<div><small>'+k+'</small><strong>'+fmt(v)+'</strong></div>').join('')+'</div>'
        +'<h3>Exploratory alternatives ('+fmt(r.proposals.length)+')</h3>'
        +(r.proposals.length?'<p>These rules are independent, not a sequence. Select and review one rule only. Copy selected rule will ask you to confirm the measured adverse changes before copying. After copying it, append it to Rulipop, save, Evaluate Rules, then return to Safe Discovery.</p>'+cards:r.stop_reason==='all_exact'?'<h3>All GOLD words are exact</h3><p>There is no measured need for exploration on this GOLD.</p>':'<h3>No exploratory rule found within the configured limits</h3><p>Consider increasing the candidate or risk budget in Advanced configuration, or review the remaining errors manually. This is a bounded search.</p>')
        +'<details class="rra-technical"><summary>Technical search details</summary><p>Maximum risk: '+fmt(r.risk_budget)+' distinct GOLD entries. '+fmt(r.eligible_hypotheses)+' candidate seeds passed preliminary filtering; '+fmt(r.audited)+' of at most '+fmt(r.audit_limit)+' were fully audited. '+fmt(r.probe_tested)+' additional follow-up hypotheses tested. Follow-up search counts are separate from the summary above. Paired PER compares words covered before and after.</p><table class="discovery-examples"><thead><tr><th>Algorithm</th><th>Generated</th><th>Tested</th></tr></thead><tbody>'+passes+'</tbody></table></details><p class="rra-small">No project files have been modified. No guarantee for unseen words.</p>';
      controls();
    }
    function render(){
      if(!report){body.innerHTML=mode==='safe'?'<p>Analyze saved GOLD and Rulipop to discover a sequence of new rules.</p><p>Each addition is verified cumulatively. Review and copy the entire sequence, then append it to Rulipop. No project files are modified.</p>':'<p>Explore new rules with a bounded, measured risk on saved GOLD. Review the adverse changes and the possible safe continuation, then choose one rule if its benefit justifies the risk. No project files are modified.</p>';controls();return;}
      if(!currentPolicy(report)){body.innerHTML=warningMarkup()+'<p>This retained report was generated using the earlier safety policy. A new analysis is required to certify proposals under the updated policy. Clear results or Analyze rules to continue.</p>';controls();return;}
      if(mode==='exploratory'){renderExplore();return;}
      const r=report,[reason,detail]=stopSummary(r);
      const counters=[['Hypotheses generated',r.generated],['Hypotheses tested',r.tested],['Search passes',r.passes.length],['Verified new rules',r.accepted_rules]];
      const cards=r.steps.map(c=>'<section class="discovery-card rra-proposal"><h3>Step '+fmt(c.step)+' · '+(c.rules.length===2?'Verified rule pair':'Verified rule')+'</h3><pre>'+escape(c.rules.join('\n'))+'</pre><div class="rra-benefit"><p><strong>Reason for proposal: '+(c.gain>0?'New exact words':'Phoneme error reduction')+'</strong></p><p class="rra-small">+'+fmt(c.gain)+' exact · '+fmt(c.phoneme_errors_reduced)+' phoneme errors reduced · '+fmt(c.correct)+' / '+fmt(r.baseline.total)+' exact after this step'+(c.rules.length===2?' · apply both rules together':'')+'</p></div><details><summary>GOLD evidence</summary><p>'+fmt(c.support_words)+' alignment hints · '+escape(names[c.mode]||c.mode)+'</p><p>Newly exact: '+escape((c.improved_words||[]).join(', ')||'—')+'</p><p>Fewer phoneme errors: '+escape((c.phoneme_improved_words||[]).join(', ')||'—')+'</p></details></section>').join('');
      const passes=r.passes.map(p=>'<tr><td>'+fmt(p.step)+'</td><td>'+escape(names[p.mode]||p.mode)+'</td><td>'+fmt(p.generated)+'</td><td>'+fmt(p.tested)+'</td><td>'+fmt(p.safe)+'</td><td>'+(p.accepted?'Yes':'No')+'</td></tr>').join('')||'<tr><td colspan="6">No search passes required.</td></tr>';
      body.innerHTML=warningMarkup()+'<div class="discovery-summary rra-block-summary rda-safe-summary">'+counters.map(([k,v])=>'<div><small>'+k+'</small><strong>'+fmt(v)+'</strong></div>').join('')+'</div><h3>'+reason+'</h3><p>'+detail+'</p>'
        +(r.accepted_rules?impact(r)+'<h3>Verified new rules · '+fmt(r.accepted_rules)+'</h3><p class="rra-small">Copy the entire sequence in order. Subsets are not independently verified.</p>'+cards:'<p class="rra-small">Nothing to copy.</p>')
        +'<details class="rra-technical"><summary>Technical search details</summary><p>Counts include repeated search passes and pair hypotheses. Numeric budgets limit extended searches per pass. All generated hypotheses removes testing limits for the main passes; hypothesis generation limits still apply. '+(r.search.max_steps===null?'No accepted-rule cap was selected.':'The selected accepted-rule budget still applies.')+' The greedy search does not establish a global optimum.</p><div class="discovery-example-scroll"><table class="discovery-examples"><thead><tr><th>Step</th><th>Algorithm</th><th>Generated</th><th>Tested</th><th>Safe</th><th>Accepted</th></tr></thead><tbody>'+passes+'</tbody></table></div></details><p class="rra-small">No project files have been modified.'+(r.accepted_rules?' Copy the complete sequence, append it at the end of Rulipop on a new line, save, then run Evaluate Rules.':'')+'</p>';
      controls();
    }
    async function openWindow(){closeMenus();const ready=Object.values(reportStores).map(store=>store.ready).filter(Boolean);if(ready.length)await Promise.all(ready);if(dialog.open){raiseWindow();return;}if(state.assistantLock||state.busy||busy||checking||copying)return;if(project!==(state.assistantProjectKey||state.projectPath))state.discoveryProjectChanged((state.assistantProjectKey||state.projectPath));else if(!report&&retained().has(project)){const saved=retained().get(project);report=saved.report;scroll=saved.scroll||0;}invalidate();syncSettings();render();status.textContent=report?'Checking retained analysis…':'Ready to analyze saved GOLD.';positionWindow();dialog.show();raiseWindow();body.scrollTop=scroll;if(report){if(state.dirty)status.textContent='Save your changes to continue.';requestCheck();}}
    function closeWindow(){if(busy||checking||copying)return;scroll=body.scrollTop;remember();captureGeometry();dialog.close();}
    $('openRuleDiscovery').addEventListener('click',openWindow);$('discoverRulesButton').addEventListener('click',openWindow);
    $('ruleDiscoveryClose').addEventListener('click',closeWindow);dialog.addEventListener('cancel',e=>{e.preventDefault();closeWindow();});dialog.addEventListener('keydown',e=>{if(e.key==='Escape'){e.preventDefault();e.stopPropagation();closeWindow();}});
    $('ruleDiscoveryClearResults').addEventListener('click',async()=>{if(busy||checking||copying||state.assistantLock)return;invalidate();report=null;previous=false;scroll=0;selected=-1;retained().delete(project);const p=project,m=mode,clearing=persist();render();body.scrollTop=0;status.textContent='Results cleared.';if(clearing)await clearing;if(project===p&&mode===m&&!report&&storageNote)status.textContent='Results cleared in memory. Browser storage could not be updated.';});
    $('discoveryMode').addEventListener('change',()=>{
      const next=$('discoveryMode').value;
      if(busy||checking||copying||state.assistantLock||!Object.hasOwn(storageKeys,next)){syncSettings();return;}
      if(next===mode)return;
      scroll=body.scrollTop;remember();invalidate();mode=next;selected=-1;storageNote='';
      const saved=retained().get(project);report=saved?.report||null;scroll=saved?.scroll||0;previous=Boolean(report);
      syncSettings();render();body.scrollTop=scroll;status.textContent=report?'Checking retained analysis…':'Ready to analyze saved GOLD.';
      if(report)requestCheck();
    });
    body.addEventListener('change',e=>{
      if(mode!=='exploratory'||!currentPolicy(report)||!available()||previous||checking||busy||copying||state.dirty||state.busy||state.assistantLock)return;
      const choice=e.target.dataset?.exploreChoice;
      if(choice!==undefined&&e.target.checked){const index=Number(choice);if(Number.isInteger(index)&&index>=0&&index<report.proposals.length){selected=index;}}
      controls();
    });
    $('ruleDiscoveryCopy').addEventListener('click',async()=>{
      if(!currentPolicy(report)||!available()||!selectionReady()||previous||pendingCheck||busy||checking||copying||state.dirty||state.busy||state.assistantLock||project!==(state.assistantProjectKey||state.projectPath))return;
      const expected=report,p=project,revision=state.editRevision,check=token,copyMode=mode,choice=selected;
      const text=copyMode==='safe'?expected.steps.flatMap(s=>s.rules).join('\n')+'\n':expected.proposals[choice].rule+'\n';
      const current=()=>currentPolicy(report)&&report===expected&&project===p&&(state.assistantProjectKey||state.projectPath)===p&&revision===state.editRevision&&check===token&&mode===copyMode&&(copyMode==='safe'||selected===choice)&&!previous&&!pendingCheck&&!state.dirty&&!state.busy&&!state.assistantLock;
      if(copyMode==='exploratory'){
        const p=expected.proposals[choice],i=p.impact;
        const risks=[['Regressions',i.regressions],['Newly covered but incorrect',i.new_incorrect],['Lost coverage',i.lost_covered],['More phoneme errors',i.phoneme_worsened],['New conflicts',i.new_conflicts]]
          .filter(([,n])=>n>0).map(([label,n])=>label+': '+fmt(n)).join('\n');
        const prompt='Copy exploratory rule?\n\n'+p.rule+'\n\n'+fmt(i.adverse_words)+' adversely affected GOLD '+(i.adverse_words===1?'entry':'entries')+'.\n'+risks
          +'\n\nBy selecting OK, you confirm that you have reviewed and accept these measured adverse changes. Only this rule will be copied.';
        if(!window.confirm(prompt)){if(current())status.textContent='Copy cancelled. No rule copied.';return;}
        if(!current())return;
      }
      copying=true;controls();status.textContent='Checking saved inputs before copying…';
      try{const hashes=await api('/api/rules/unused/inputs');if(!current())return;if(!matches(hashes,expected.input_hashes)){invalidate();status.textContent='Saved inputs changed. Nothing copied; checking automatically…';requestCheck();return;}await copyBriefText(text);if(current()){status.textContent=copyMode==='safe'?'Copied complete verified sequence ('+fmt(expected.accepted_rules)+' rules). Append at the end of Rulipop, save and evaluate.':'Copied one exploratory rule. Append it, save, Evaluate Rules, then return to Safe Discovery.';toast(copyMode==='safe'?'Verified rules copied.':'Exploratory rule copied.');}}
      catch(err){if(current())status.textContent='Copy failed: '+readableError(err.message);}finally{copying=false;controls();}
    });
    $('ruleDiscoveryAnalyze').addEventListener('click',async()=>{
      if(busy||checking||copying||state.assistantLock||state.busy||state.dirty)return;
      if(!startAnalysisLock('rda'))return;
      let terminal=false;const runProject=(state.assistantProjectKey||state.projectPath);changedDuringRun=false;invalidate();busy=true;controls();$('ruleDiscoveryCancel').disabled=false;showProgress({phase:mode==='safe'?'safe_preparing':'explore_preparing',message:'Starting analysis…'});body.scrollTop=0;
      try{let job=await api('/api/rules/discover/start',{method:'POST',body:JSON.stringify(settings())});const id=job.job_id;
        while(job.status==='running'){showProgress(job);await new Promise(resolve=>setTimeout(resolve,250));job=await api('/api/rules/discover/status');if(job.job_id!==id)throw new Error('Analysis was replaced by another job.');}
        terminal=true;if(runProject!==(state.assistantProjectKey||state.projectPath))return;
        if(job.status==='completed'){if(!isReport(job.result))throw new Error('Restart the SweetG2P Python server to enable the updated RDA safety criteria.');report=job.result;selected=-1;previous=changedDuringRun||state.dirty;scroll=0;await remember();status.textContent=previous?'Results outdated due to editor changes.':(mode==='safe'?'Analysis complete. Verified sequence: '+fmt(report.accepted_rules)+' rules.':'Analysis complete. '+fmt(report.proposals.length)+' exploratory alternatives. Review one at a time.')+' No files changed.'+storageNote;}
        else if(job.status==='cancelled'){previous=Boolean(report);staleReason='Analysis cancelled. Previous results retained. Reopen the assistant to check their validity automatically.';status.textContent='Analysis cancelled. Previous results retained, if any. No project files changed.';}
        else throw new Error(job.error||'Analysis failed.');
      }catch(err){previous=Boolean(report);staleReason='Analysis failed. Previous results retained. Reopen the assistant to check their validity automatically.';status.textContent='Analysis failed: '+readableError(err.message);}
      finally{if(terminal)releaseAnalysisLock('rda');else void reconcileAnalysisLock('rda');busy=false;render();body.scrollTop=0;if(terminal&&changedDuringRun&&report)requestCheck();}
    });
    $('ruleDiscoveryCancel').addEventListener('click',async()=>{if(!busy)return;$('ruleDiscoveryCancel').disabled=true;try{await api('/api/rules/discover/cancel',{method:'POST'});}catch(err){status.textContent='Cancellation failed: '+readableError(err.message);$('ruleDiscoveryCancel').disabled=false;}});
    syncSettings();controls();
  }


  // 066BO: token-aware phoneme migration.  Preview is strictly read-only.
  function setPhonemeReplaceBusy(busy, message){
    state.phonemeReplaceBusy=busy;
    $('phonemeReplacePreview').disabled=busy;
    $('phonemeReplaceApply').disabled=busy||!state.phonemeReplaceReport?.changed_keys?.length;
    $('phonemeReplaceFrom').disabled=busy;
    $('phonemeReplaceTo').disabled=busy;
    if(message)$('phonemeReplaceStatus').textContent=message;
  }
  function clearPhonemeReplacePreview(){
    state.phonemeReplaceReport=null;
    $('phonemeReplaceApply').disabled=true;
    $('phonemeReplaceReport').innerHTML='<p class="em-assistant-disclaimer">Preview changes to inspect all affected linguistic source files before applying.</p>';
    $('phonemeReplaceStatus').textContent='No changes made.';
  }
  function openPhonemeReplace(){
    closeMenus();
    clearPhonemeReplacePreview();
    $('phonemeReplaceFrom').value='';$('phonemeReplaceTo').value='';
    $('phonemeReplaceDialog').showModal();
    $('phonemeReplaceFrom').focus();
  }
  function renderPhonemeReplace(report){
    const rows=(report.files||[]).filter(row=>row.changed);
    const changed=rows.length;
    const summary=`<div class="phoneme-replace-summary"><strong>${fmt(report.total_occurrences)}</strong> phoneme-token occurrence(s) in <strong>${changed}</strong> source file(s).
      ${report.merge?'<p>This will merge two declared phonemes. The obsolete inventory entry will be removed after validation.</p>':'<p>The replacement symbol will be declared in Phonemes.phn.</p>'}</div>`;
    const details=rows.map(row=>`<details class="phoneme-replace-file"><summary><span>${escape(row.filename)}</span><span>${fmt(row.occurrences)} occurrence(s)</span></summary>
      <div class="phoneme-replace-diff">${(row.examples||[]).map(sample=>`<div class="phoneme-replace-diff-row"><span class="muted">Line ${sample.line}</span>
        <div class="before">− ${escape(sample.before)}</div><div class="after">+ ${escape(sample.after)}</div></div>`).join('')||'<span>No sample lines.</span>'}
        ${row.occurrences>8?'<p class="em-assistant-disclaimer">Showing the first affected lines only; all occurrences will be replaced.</p>':''}</div></details>`).join('');
    $('phonemeReplaceReport').innerHTML=summary+details+
      '<p class="phoneme-replace-note">Review the affected files before confirming. A complete backup will be created before any source is changed. Saved EM results and evaluation snapshots will not be rewritten.</p>';
    $('phonemeReplaceApply').disabled=!changed;
  }
  async function previewPhonemeReplace(){
    if(state.dirty){toast('Save or discard unsaved editor changes before previewing a project-wide replacement.',true);return;}
    const source=$('phonemeReplaceFrom').value.trim(),target=$('phonemeReplaceTo').value.trim();
    if(!source||!target){toast('Enter both phoneme symbols.',true);return;}
    setPhonemeReplaceBusy(true,'Checking phoneme references and validating staged files…');
    try{
      const report=await api('/api/phonemes/replace/preview',{method:'POST',body:JSON.stringify({project:state.projectPath,source,target})});
      if(!$('phonemeReplaceDialog').open)return;
      state.phonemeReplaceReport=report;renderPhonemeReplace(report);
      $('phonemeReplaceStatus').textContent=report.changed_keys?.length?'Preview complete. No files changed.':'No matching occurrences.';
    }catch(err){state.phonemeReplaceReport=null;$('phonemeReplaceApply').disabled=true;
      $('phonemeReplaceReport').innerHTML=`<p class="em-assistant-warning">${escape(err.message)}</p>`;
      $('phonemeReplaceStatus').textContent='Preview failed. No files changed.';
    }finally{setPhonemeReplaceBusy(false);}
  }
  async function applyPhonemeReplace(){
    const r=state.phonemeReplaceReport;
    if(!r||!r.changed_keys?.length||state.phonemeReplaceBusy)return;
    if(state.dirty){toast('Save your editor changes before applying.',true);return;}
    const count=r.total_occurrences,files=r.changed_keys.length;
    if(!window.confirm(`Replace ${r.source} → ${r.target} in ${files} linguistic source files (${count} occurrences)?\n\nA backup will be created first. Saved EM mappings will NOT be rewritten. The project may need revalidation and EM retraining.`))return;
    setPhonemeReplaceBusy(true,'Applying the confirmed replacement and creating backup…');
    try{
      const answer=await api('/api/phonemes/replace/apply',{method:'POST',body:JSON.stringify({
        project:r.project,source:r.source,target:r.target,expected_hashes:r.hashes
      })});
      if(!answer.changed){$('phonemeReplaceStatus').textContent='Nothing to modify.';return;}
      $('phonemeReplaceDialog').close();
      // Keep the current results tab and editor position; refresh only the
      // active file's cached content, not the user's whole workspace.
      const active=state.activeFile;
      if((answer.files||[]).includes(active)){
        captureEditorPosition();state.activeFile=null;
        await openFile(active);
      }
      markSnapshotOutdated('phonemes');
      if(state.keyboardOpen)await loadCharacterKeyboard();
      toast(`Replaced ${answer.occurrences} phoneme token(s). Backup: ${answer.backup}`);
      clearPhonemeReplacePreview();
    }catch(err){$('phonemeReplaceStatus').textContent='Could not apply: '+err.message;
      toast('Phoneme replacement: '+err.message,true);
    }finally{setPhonemeReplaceBusy(false);}
  }
  function setupPhonemeReplace(){
    $('openPhonemeReplace').addEventListener('click',openPhonemeReplace);
    $('phonemeReplaceClose').addEventListener('click',()=>{if(!state.phonemeReplaceBusy)$('phonemeReplaceDialog').close();});
    $('phonemeReplaceDialog').addEventListener('cancel',e=>{if(state.phonemeReplaceBusy)e.preventDefault();});
    $('phonemeReplacePreview').addEventListener('click',previewPhonemeReplace);
    $('phonemeReplaceApply').addEventListener('click',applyPhonemeReplace);
    ['phonemeReplaceFrom','phonemeReplaceTo'].forEach(id=>$(id).addEventListener('input',clearPhonemeReplacePreview));
  }

  let partitionBusy=false, partitionDraft=null, generalizationBusy=false, generalizationData=null, revealedDev=null;
  const partitionPost=(path,body)=>api('/api/partitions/'+path,{method:'POST',body:JSON.stringify(body)});
  function partitionCounts(data){
    return '<div class="discovery-summary">'+[['TRAIN',data.train],['DEVELOPMENT',data.dev],['TEST',data.test]].map(([name,n])=>'<div><small>'+name+'</small><strong>'+fmt(n)+'</strong></div>').join('')+'</div>';
  }
  function syncPartitionControls(){
    const method=$('partitionMethod').value;
    $('partitionSplit').hidden=method!=='split';
    $('partitionImport').hidden=method!=='import';
    $('partitionTest').textContent=String(100-Number($('partitionTrain').value)-Number($('partitionDev').value));
    for(const id of ['partitionMethod','partitionTrain','partitionDev','partitionSeed','partitionDevFile','partitionTestFile','partitionConfirm'])$(id).disabled=partitionBusy;
    $('partitionClose').disabled=partitionBusy;
    $('partitionPreview').disabled=partitionBusy||$('partitionSetup').hidden;
    $('partitionConfirmLabel').hidden=!partitionDraft;
    $('partitionCreate').disabled=partitionBusy||!partitionDraft||!$('partitionConfirm').checked||$('partitionSetup').hidden;
  }
  function invalidatePartitionPreview(){
    partitionDraft=null;$('partitionConfirm').checked=false;
    $('partitionPreviewResult').replaceChildren();syncPartitionControls();
  }
  async function openPartitions(){
    if(state.busy||state.assistantLock||partitionBusy||generalizationBusy)return;
    if(!(await ensureSaved()))return;
    const dialog=$('partitionDialog');
    partitionBusy=true;invalidatePartitionPreview();
    $('partitionBlockedReason').hidden=true;
    $('partitionBlockedReason').textContent='';
    $('partitionStatus').textContent='Reading saved project…';
    if(!dialog.open)dialog.showModal();
    try{
      const data=await api('/api/partitions/status');
      $('partitionSetup').hidden=data.present;
      $('partitionExisting').hidden=!data.present;
      $('partitionPreview').hidden=data.present;
      $('partitionCreate').hidden=data.present;
      if(data.present){
        $('partitionExisting').innerHTML=data.valid
          ?'<h3>Frozen evaluation partitions</h3>'+partitionCounts(data)+'<p>DEVELOPMENT and TEST remain unchanged when TRAIN grows. Use Generalization Assessment to run reserved evaluations.</p>'
          :'<p class="em-assistant-warning">'+escape(data.message)+'</p><p>Restore the original files outside SweetG2P. No new split can be created over this experiment.</p>';
        $('partitionStatus').textContent=data.valid?'Existing experiment · '+(data.method==='split'?'Generated split':'Imported partitions'):'Partition integrity check failed.';
      }else{
        const splitOption=$('partitionMethod').querySelector('option[value="split"]');
        splitOption.disabled=!data.split_allowed;
        $('partitionMethod').value=data.split_allowed?'split':'import';
        if(!data.split_allowed){
          $('partitionBlockedReason').textContent=data.split_block_reason||
            'Partitioning is unavailable for this project. Check the saved project files or import independent evaluation partitions.';
          $('partitionBlockedReason').hidden=false;
        }
        $('partitionStatus').textContent=data.split_allowed?'Ready to preview.':'Partition existing corpus is unavailable.';
      }
      $('openGeneralization').hidden=!data.present;
    }catch(err){$('partitionSetup').hidden=true;$('partitionExisting').hidden=false;$('partitionExisting').textContent=readableError(err.message);}
    finally{partitionBusy=false;syncPartitionControls();}
  }
  async function readPartitionFile(id){
    const file=$(id).files[0];
    if(!file)throw new Error('Choose both evaluation files.');
    if(file.size>2500000)throw new Error('A selected file exceeds 2.5 MB.');
    try{return new TextDecoder('utf-8',{fatal:true}).decode(await file.arrayBuffer());}
    catch{throw new Error('A selected file is not valid UTF-8.');}
  }
  async function previewPartitions(){
    if(partitionBusy)return;
    invalidatePartitionPreview();partitionBusy=true;syncPartitionControls();
    $('partitionStatus').textContent='Validating saved GOLD and independent partitions…';
    try{
      const method=$('partitionMethod').value;
      const draft={method};
      if(method==='split'){
        for(const [id,key] of [['partitionTrain','train_percent'],['partitionDev','dev_percent'],['partitionSeed','seed']]){
          if(!$(id).value||!$(id).checkValidity())throw new Error('Enter valid integer percentages and seed.');
          draft[key]=Number($(id).value);
        }
        if(draft.train_percent+draft.dev_percent>=100)throw new Error('Leave a positive percentage for TEST.');
      }else{
        draft.dev_text=await readPartitionFile('partitionDevFile');draft.test_text=await readPartitionFile('partitionTestFile');
      }
      const result=await partitionPost('preview',draft);
      partitionDraft={...draft,token:result.token};
      $('partitionPreviewResult').innerHTML='<h3>Partition preview</h3>'+partitionCounts(result)+'<p class="rra-small">No files have been changed. '+(result.method==='split'?'Reserved entries are removed from the ordinary corpus; the original is backed up.':'TRAIN is preserved byte for byte.')+'</p>';
      $('partitionStatus').textContent='Preview complete. Review and confirm.';
    }catch(err){$('partitionStatus').textContent=readableError(err.message);}
    finally{partitionBusy=false;syncPartitionControls();}
  }
  async function createPartitions(){
    if(partitionBusy||!partitionDraft||!$('partitionConfirm').checked)return;
    if(!window.confirm('Create frozen DEVELOPMENT and TEST partitions?\n\nConfirm that these reserved words have not influenced rule development, EM training or configuration selection. The partition sizes cannot be changed in SweetG2P.'))return;
    if(window.SweetResearchNotes?.beforeProjectChange&&!(await window.SweetResearchNotes.beforeProjectChange())){
      $('partitionStatus').textContent='Save Notes.txt before creating partitions.';return;
    }
    partitionBusy=true;syncPartitionControls();$('partitionStatus').textContent='Creating and securing evaluation partitions…';
    try{
      await partitionPost('create',{...partitionDraft,confirmed:true});
      partitionDraft=null;
      $('partitionDialog').close();
      await reloadProject();
      toast('Frozen evaluation partitions created.');
    }catch(err){$('partitionStatus').textContent=readableError(err.message);}
    finally{partitionBusy=false;syncPartitionControls();}
  }
  const heldRate=v=>v===null||v===undefined?'—':String(v)+'%';
  function heldMetrics(record,data){
    const m=record.metrics;
    const current=record.system===data.system;
    return '<h3>'+ (record.partition==='dev'?'DEVELOPMENT':'TEST')+' · latest evaluation</h3><p class="rra-small">'+escape(record.date.replace('T',' ').replace('+00:00',' UTC'))+' · System '+escape(record.system.slice(0,12))+' · '+(current?'Current saved system':'Earlier system')+(assistantDuration(record.elapsed_seconds)?' · Evaluation time: '+assistantDuration(record.elapsed_seconds):'')+'</p>'+
      '<div class="discovery-summary">'+[['Accuracy',heldRate(m.accuracy)],['Coverage',heldRate(m.coverage)],['PER (completed)',heldRate(m.per_on_completed)]].map(([k,v])=>'<div><small>'+k+'</small><strong>'+escape(v)+'</strong></div>').join('')+'</div>'+
      '<div class="em-assistant-table-scroll"><table class="em-assistant-table"><thead><tr><th>Metric</th><th>Count</th></tr></thead><tbody>'+
      [['GOLD words',m.gold],['Correct',m.correct],['Incorrect',m.incorrect],['Uncovered',m.uncovered],['Conflicts',m.conflicts],['Complete pronunciations',m.complete],['Lexical exceptions used',m.lexicon],['Phoneme errors',m.per_edit_count],['Reference phonemes (completed)',m.per_reference_phonemes],['Completed GOLD words (PER)',m.per_completed_gold]].map(([k,v])=>'<tr><td>'+k+'</td><td>'+fmt(v)+'</td></tr>').join('')+
      '</tbody></table></div><p class="rra-small">Accuracy = exact words / all GOLD. Coverage = complete pronunciations / all GOLD. PER = phoneme edits / reference phonemes for completed GOLD only.</p>'+
      (record.partition==='dev'?'<button class="mini-btn" id="generalizationReveal" type="button" '+(current&&!generalizationBusy?'':'disabled')+'>Reveal DEVELOPMENT errors…</button>':'<p class="rra-small">TEST entries remain hidden, including after evaluation.</p>');
  }
  function renderGeneralization(){
    const data=generalizationData,body=$('generalizationBody');
    $('generalizationClose').disabled=generalizationBusy;
    for(const id of ['generalizationDev','generalizationTest'])$(id).disabled=generalizationBusy||!data?.valid;
    if(!data){body.textContent='Reading frozen partition status…';return;}
    if(!data.valid||!data.present){body.innerHTML='<p class="em-assistant-warning">'+escape(data.message||'No evaluation partitions have been created.')+'</p>';return;}
    const dev=data.evaluations.filter(r=>r.partition==='dev'),test=data.evaluations.filter(r=>r.partition==='test');
    const lastDev=dev[dev.length-1],lastTest=test[test.length-1];
    const changedTest=test.some(r=>r.system!==data.system);
    body.innerHTML=partitionCounts(data)+
      '<p>Evaluate the saved Rulipop system without changing TRAIN results. DEVELOPMENT is for iterative validation; repeated consultation can bias development. Reserve TEST for the final system.</p>'+
      '<p class="rra-small">Current system: '+escape(data.system.slice(0,12))+' · DEVELOPMENT evaluations: '+fmt(dev.length)+' · TEST evaluations: '+fmt(test.length)+' · DEVELOPMENT error disclosures: '+fmt(data.reveals.length)+'</p>'+
      (changedTest?'<p class="em-assistant-warning">TEST has already been evaluated with a different system. A new result after adaptation is not an independent final test.</p>':'')+
      (lastDev?heldMetrics(lastDev,data):'<h3>DEVELOPMENT</h3><p class="rra-small">No evaluation yet.</p>')+
      (revealedDev&&lastDev?.id===revealedDev.id?'<div class="partition-errors"><h3>Revealed DEVELOPMENT errors ('+fmt(revealedDev.errors.length)+')</h3><table class="em-assistant-table"><thead><tr><th>Word</th><th>GOLD</th><th>Actual output</th><th>Status</th></tr></thead><tbody>'+revealedDev.errors.map(r=>'<tr><td>'+escape(r.word)+'</td><td>'+escape(r.reference.join(' '))+'</td><td>'+escape(r.phonemes.join(' '))+'</td><td>'+escape(r.status)+'</td></tr>').join('')+'</tbody></table></div><button id="generalizationHide" class="mini-btn" type="button">Hide DEVELOPMENT errors</button>':'')+
      (lastTest?heldMetrics(lastTest,data):'<h3>TEST</h3><p class="rra-small">Not yet evaluated. Keep it reserved until development is complete.</p>')+
      '<details class="partition-history"><summary>Evaluation history ('+fmt(data.evaluations.length)+')</summary><div class="em-assistant-table-scroll"><table class="em-assistant-table"><thead><tr><th>Evaluation (UTC)</th><th>Set</th><th>System</th><th>Accuracy</th><th>Coverage</th><th>PER</th><th>Words</th></tr></thead><tbody>'+
      [...data.evaluations].reverse().map(r=>'<tr><td>'+escape(r.date.replace('T',' ').replace('+00:00',''))+'</td><td>'+(r.partition==='dev'?'DEV':'TEST')+'</td><td title="'+escape(r.system)+'">'+escape(r.system.slice(0,12))+'</td><td>'+heldRate(r.metrics.accuracy)+'</td><td>'+heldRate(r.metrics.coverage)+'</td><td>'+heldRate(r.metrics.per_on_completed)+'</td><td>'+fmt(r.metrics.gold)+'</td></tr>').join('')+
      '</tbody></table></div><p class="rra-small">Full fingerprints, aggregate metrics and disclosure history are preserved in project metadata.</p></details>';
    $('generalizationReveal')?.addEventListener('click',()=>revealDev(lastDev.id));
    $('generalizationHide')?.addEventListener('click',()=>{revealedDev=null;renderGeneralization();});
  }
  async function refreshGeneralization(){
    generalizationData=await api('/api/partitions/status');renderGeneralization();
  }
  async function openGeneralization(){
    if(state.assistantLock||state.busy||partitionBusy||generalizationBusy)return;
    if(!(await ensureSaved()))return;
    revealedDev=null;generalizationData=null;generalizationBusy=true;
    $('generalizationDialog').showModal();renderGeneralization();
    $('generalizationStatus').textContent='Checking frozen partitions…';
    try{await refreshGeneralization();$('generalizationStatus').textContent=generalizationData.valid?'Ready to evaluate saved system.':'Partition integrity check failed.';}
    catch(err){$('generalizationStatus').textContent=readableError(err.message);}
    finally{generalizationBusy=false;renderGeneralization();}
  }
  async function runGeneralization(target){
    if(generalizationBusy||!generalizationData?.valid)return;
    if(target==='test'){
      const adapted=generalizationData.evaluations.some(r=>r.partition==='test'&&r.system!==generalizationData.system);
      const message=adapted?'TEST has been consulted with a different system. This reevaluation may be biased by adaptation.':'TEST is intended for the final saved system, not for selecting rules or configurations.';
      if(!window.confirm(message+'\n\nEvaluate TEST now? Only aggregate metrics will be shown. This evaluation will be recorded.'))return;
    }
    generalizationBusy=true;revealedDev=null;renderGeneralization();
    $('generalizationStatus').textContent='Evaluating '+(target==='dev'?'DEVELOPMENT':'TEST')+' with saved G2P rules…';
    try{await partitionPost('evaluate',{target,confirmed:target==='test',expected_system:generalizationData.system});await refreshGeneralization();$('generalizationStatus').textContent='Evaluation recorded. TRAIN results unchanged.';}
    catch(err){$('generalizationStatus').textContent=readableError(err.message);}
    finally{generalizationBusy=false;renderGeneralization();}
  }
  async function revealDev(id){
    if(generalizationBusy||!window.confirm('Reveal individual DEVELOPMENT errors?\n\nThis disclosure will be recorded. You may introduce bias if you adapt the system to these words. They will not be used automatically by any assistant.'))return;
    generalizationBusy=true;renderGeneralization();
    $('generalizationStatus').textContent='Reproducing DEVELOPMENT evaluation…';
    try{
      const result=await partitionPost('reveal-dev',{evaluation_id:id,confirmed:true});
      revealedDev={id,errors:result.errors};await refreshGeneralization();$('generalizationStatus').textContent='DEVELOPMENT error disclosure recorded.';
    }catch(err){$('generalizationStatus').textContent=readableError(err.message);}
    finally{generalizationBusy=false;renderGeneralization();}
  }
  function setupPartitions(){
    for(const id of ['partitionMethod','partitionTrain','partitionDev','partitionSeed','partitionDevFile','partitionTestFile'])$(id).addEventListener('change',invalidatePartitionPreview);
    for(const id of ['partitionTrain','partitionDev','partitionSeed'])$(id).addEventListener('input',invalidatePartitionPreview);
    $('partitionConfirm').addEventListener('change',syncPartitionControls);
    $('partitionPreview').addEventListener('click',previewPartitions);
    $('partitionCreate').addEventListener('click',createPartitions);
    $('partitionClose').addEventListener('click',()=>{if(!partitionBusy)$('partitionDialog').close();});
    $('partitionDialog').addEventListener('cancel',e=>{if(partitionBusy)e.preventDefault();});
    $('partitionDialog').addEventListener('close',()=>{invalidatePartitionPreview();$('partitionDevFile').value='';$('partitionTestFile').value='';});
    $('generalizationDev').addEventListener('click',()=>runGeneralization('dev'));
    $('generalizationTest').addEventListener('click',()=>runGeneralization('test'));
    $('generalizationClose').addEventListener('click',()=>{if(!generalizationBusy)$('generalizationDialog').close();});
    $('generalizationDialog').addEventListener('cancel',e=>{if(generalizationBusy)e.preventDefault();});
    $('generalizationDialog').addEventListener('close',()=>{revealedDev=null;generalizationData=null;$('generalizationBody').replaceChildren();});
  }

  function menuAction(action){
    closeMenus();
    if(action==='new'||action==='open'||action==='import-files'||action==='save-as'||action==='rename-project'||action==='download'||action==='download-full')return projectAction(action);
    if(action==='close-project')return closeCurrentProject();
    if(action==='rename')return renameFile(state.activeFile);
    if(action==='save')return saveActive();
    if(action==='export')return exportG2P();
    if(action==='undo'||action==='redo'){return state.config ? (emHistoryActive()?emUndoRedo(action==='undo'?-1:1):undefined) : historyEdit(action==='undo'?-1:1);}
    if(['find','replace','go-line'].includes(action)){
      if(window.SweetResearchNotes?.searchIsActive?.())return window.SweetResearchNotes.search(action);
      if(action==='find')return findInEditor();
      if(action==='replace')return findInEditor(true);
      return goToLineInEditor();
    }
    if(action==='select-all'){if(state.config){toast('Select all is available in the text editor.');return;}$('sourceText').focus();$('sourceText').select();return;}
    if(action==='corpus-partitioning')return openPartitions();
    if(action==='generalization-assessment')return openGeneralization();
    if(action==='evaluation-history'){openEvaluationHistory();return;}
    if(action==='diagnostics'){openDiagnostics();return;}
    if(action==='reset-layout'){for(const id of ['splitterLeft','splitterRight'])$(id).dispatchEvent(new Event('dblclick'));return;}
    if(action==='help-center'){window.SweetHelpCenter.open();return;}
    if(action==='standalone-guide'){openStandaloneGuide();return;}
    if(action==='about'){
      window.alert('SweetG2P\nA Suite for Linguist-Guided Grapheme-to-Phoneme Development\n\nAuthor: Carlos Daniel Hernández Mena\n\nThis software was developed with assistance from ChatGPT, an AI assistant by OpenAI.\n\nRulipop: the declarative G2P rules language.');
    }
  }
  function setupMenus(){
    document.querySelectorAll('.app-menu').forEach(menu=>{
      const summary=menu.querySelector(':scope > summary');
      // Mouse click: close siblings before the native <details> toggle occurs.
      if(summary)summary.addEventListener('click',()=>closeMenus(menu));
      // Keyboard, programmatic or accessibility-driven opening: same rule.
      menu.addEventListener('toggle',()=>{if(menu.open)closeMenus(menu);});
    });
    document.querySelectorAll('[data-menu-action]').forEach(el=>el.addEventListener('click',()=>menuAction(el.dataset.menuAction)));
    document.addEventListener('click',e=>{if(!e.target.closest('.app-menu'))closeMenus();});
  }
  async function initialize() {
    installAnalysisLockGuards();
    setupPartitions();
    $('assistantRecoveryCancel').addEventListener('click',async()=>{try{await api('/api/rules/discover/cancel',{method:'POST'});}catch(err){toast('Cancellation failed: '+readableError(err.message),true);}});
    $('evaluationHistoryClose').addEventListener('click',()=> $('evaluationHistoryDialog').close());
    $('evaluationHistoryDone').addEventListener('click',()=> $('evaluationHistoryDialog').close());
    setupConfigEvents();
    $('tabToolbar').addEventListener('input',e=>{if(e.target.closest('#quickCoverageForm'))updateQuickCoverageDraft(e.target);});
    $('tabToolbar').addEventListener('change',e=>{if(e.target.closest('#quickCoverageForm'))updateQuickCoverageDraft(e.target);});
    $('tabToolbar').addEventListener('submit',e=>{if(e.target.id==='quickCoverageForm'){e.preventDefault();previewQuickCoverage();}});
    $('tabContent').addEventListener('click',e=>{
      if(e.target.closest('[data-copy-quick-gold]'))copyQuickGoldExamples();
    });
    $('tabToolbar').addEventListener('click',e=>{if(e.target.closest('[data-quick-track]'))trackQuickCoverage();
      if(e.target.closest('[data-copy-missing-phonemes]'))copyMissingPhonemes();
      if(e.target.closest('[data-generate-collection-brief]'))generateCollectionBrief();
      if(e.target.closest('[data-open-collection-brief]'))openCollectionBrief();
      if(e.target.closest('[data-copy-collection-brief]'))copyCollectionBrief();
      if(e.target.closest('[data-open-advanced]'))openAdvancedCoverage();});
    setupAdvancedCoverage();
    const evidenceHost=$('evaluationPanel');
    evidenceHost.addEventListener('click',e=>{
      const page=e.target.closest('[data-rule-page]');
      if(page)navigateRuleEvidencePage(page.dataset.rulePage);
      const evidence=e.target.closest('[data-evidence-input]');
      if(evidence){
        const line=Number(evidence.closest('.rule-evidence-item')?.dataset.line||0);
        previewRuleSpelling(evidence.dataset.evidenceInput,line);
      }
    });
    evidenceHost.addEventListener('submit',e=>{
      if(e.target.id==='ruleEvidencePageForm'){
        e.preventDefault();navigateRuleEvidencePage($('ruleEvidencePageInput')?.value);
      }
    });
    evidenceHost.addEventListener('change',e=>{
      if(e.target.id==='ruleEvidenceFilter'){
        state.ruleEvidenceFilter=e.target.value;state.ruleEvidencePage=1;state.ruleEvidenceScrollTop=0;
        if(state.ruleEvidence?.paging)requestRuleEvidencePage();else renderRuleEvidenceList();
      }
    });
    evidenceHost.addEventListener('input',e=>{
      if(e.target.id==='ruleEvidenceSearch'){
        state.ruleEvidenceSearch=e.target.value;state.ruleEvidencePage=1;state.ruleEvidenceScrollTop=0;
        if(state.ruleEvidence?.paging)requestRuleEvidencePage(180);else renderRuleEvidenceList();
      }
    });
    evidenceHost.addEventListener('scroll',e=>{
      if(e.target.id==='ruleEvidenceList')state.ruleEvidenceScrollTop=e.target.scrollTop;
    },true);
    setupResizablePanels();
    setupMenus();
    setupEMAssistant();
    setupRuleDiscovery();setupRuleRefinement();setupMaintenance();setupLexicalAssistant();setupPhonemeReplace();
    setupSortLines();
    setupStandaloneGuide();
    setupCollectionBrief();
    setupProjectBrowser();
    setupFind();
    $('saveButton').addEventListener('click',saveActive);
    $('editorZoomOut').addEventListener('click',()=>setEditorZoom(state.editorZoom-EDITOR_ZOOM_STEP));
    $('editorZoomIn').addEventListener('click',()=>setEditorZoom(state.editorZoom+EDITOR_ZOOM_STEP));
    $('editorZoomReset').addEventListener('click',()=>setEditorZoom(100));
    setupCharacterKeyboard();
    $('runButton').addEventListener('click',run);
    $('validateCorpusButton').addEventListener('click',validateCorpus);
    $('requestButton').addEventListener('click',analyzeCorpus);
    $('emButton').addEventListener('click',trainEM);
    $('closeDiagnosticsButton').addEventListener('click',closeDiagnostics);
    $('exportG2PButton').addEventListener('click',exportG2P);
    // While EM is active or has failed, its progress/diagnostic remains visible.
    // Only a successfully completed job may be collapsed by the user.
    $('emTrainingPanel').querySelector('.em-training-head').addEventListener('click',e=>{
      if(state.emProgress && state.emProgress.status!=='completed')e.preventDefault();
    });
    window.SweetEditorStatus?.observe($('sourceText'),updateEditorStatus);
    $('sourceText').addEventListener('input',()=>{updateLineNumbers();rememberUndo();setDirty(true);scheduleWorkspaceUI();if(!$('findBar').hidden)computeFindMatches();});
    $('sourceText').addEventListener('scroll',()=>{$('lineNumbers').scrollTop=$('sourceText').scrollTop;renderFindHighlights();scheduleWorkspaceUI();});
    $('sourceText').addEventListener('keyup',scheduleWorkspaceUI);
    $('sourceText').addEventListener('mouseup',scheduleWorkspaceUI);
    $('sourceText').addEventListener('blur',()=>{if(!state.restoring)rememberWorkspaceUI();});
    $('sourceText').addEventListener('keydown',e=>{
      // 066Z: Gedit-style line commenting, only when the source editor has
      // focus. Every invocation adds/removes exactly one leading # per line.
      if((e.ctrlKey||e.metaKey) && !e.altKey && e.key.toLowerCase()==='m'){
        e.preventDefault();
        window.SweetLineComments.applyToTextarea(e.target,e.shiftKey);
        return;
      }
      if(e.key==='Tab'){
        e.preventDefault();
        const el=e.target,s=el.selectionStart,t=el.selectionEnd;
        // GOLD corpus and lexical TSV require an actual U+0009 tab, NOT indentation spaces.
        const insertion=(state.activeFile==='corpus'||state.activeFile==='exceptions')?'\t':'    ';
        el.value=el.value.slice(0,s)+insertion+el.value.slice(t);
        el.selectionStart=el.selectionEnd=s+insertion.length;
        updateLineNumbers();rememberUndo();setDirty(true);updateEditorStatus();
      }
    });
    document.addEventListener('keydown',e=>{
      if($('helpCenterDialog')?.open)return;
      const key=e.key.toLowerCase(),mod=e.ctrlKey||e.metaKey;
      const emTarget=emHistoryActive() && (e.target===document.body || $('configView').contains(e.target));
      if(mod && emTarget && (key==='z'||key==='y')){
        e.preventDefault();emUndoRedo(key==='y'||e.shiftKey?1:-1);return;
      }
      if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='s'){e.preventDefault();saveActive();}
      if(mod&&e.key==='Enter'){e.preventDefault();run();}
      if(mod&&!e.altKey&&key==='f'){e.preventDefault();findInEditor();}
      if(mod&&!e.altKey&&key==='h'){e.preventDefault();findInEditor(true);}
      if(mod&&!e.altKey&&key==='i'){e.preventDefault();goToLineInEditor();}
      if(mod&&key==='g'){e.preventDefault();if(!$('findBar').hidden)moveFind(e.shiftKey?-1:1);}
      if(!state.config&&mod&&key==='z'){e.preventDefault();historyEdit(e.shiftKey?1:-1);}
      if(!state.config&&mod&&key==='y'){e.preventDefault();historyEdit(1);}
      if(e.key==='Escape'){if(goLineController?.visible())goLineController.close('cancel');closeProjectBrowser();closeFind();closeDialog();closeDiagnostics();closeMenus();}
    });
    document.querySelectorAll('[data-tab]').forEach(b=>b.addEventListener('click',()=>switchTab(b.dataset.tab)));
    $('dialogClose').onclick=closeDialog;$('dialogCancel').onclick=closeDialog;
    $('dialogOverlay').addEventListener('click',e=>{if(e.target===$('dialogOverlay'))closeDialog();});
    window.addEventListener('beforeunload',e=>{if(state.dirty||window.SweetResearchNotes.dirty()){e.preventDefault();e.returnValue='';}});
    try {
      const live=await api('/api/rules/discover/status').catch(()=>null);
      if(live?.status==='running'){state.assistantLock='reconnect';syncAnalysisLock();void reconcileAnalysisLock('reconnect');}
      await reloadProject(false);if(state.assistantLock)syncAnalysisLock();
    }catch(err){toast('Could not open project: '+err.message,true);$('tabContent').innerHTML=`<div class="empty">${escape(err.message)}</div>`;}
  }
  initialize();
})();
