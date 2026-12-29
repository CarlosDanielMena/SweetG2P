/* 066AL — G2P Case Organizer: row actions, editable headings, Ctrl+F and robust shortcuts. No project API calls,
 * no localStorage, no network requests. TSV import/export is explicit and editable.
 */
(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const state = {
    rows: [], original: [], ids: 0, selection: null, history: [], future: [],
    exported: true, pointer: null, scrollFrame: 0, dragIds: [], drop: null, contextIndex: null,
    clipboard: '', lastSearchField: 'coGrapheme',
  };
  const text = value => String(value ?? '');
  // Blank rows export as truly empty lines (not fake words or placeholder tokens).
  // An extra line terminator preserves trailing blank rows when the text is imported again.
  const asTSV = rows => rows.map(row => row.separator ? (row.label ? `# ${row.label}` : '') : `${row.word}\t${row.gold}`).join('\n')
    + (rows.at(-1)?.separator ? '\n' : '');
  const cloneRows = rows => rows.map(row => ({...row}));
  function parseTSV(input) {
    const rows=[]; const rejected=[];
    const rawText=text(input).replace(/\r\n?/g,'\n');
    const lines=rawText.split('\n');
    // Ignore one optional final line terminator, but retain intentional separators.
    if(rawText.endsWith('\n'))lines.pop();
    lines.forEach((raw, i) => {
      if(!raw.trim()){
        // A completely empty import is not a separator, but a copied blank row is.
        if(rawText)rows.push({id:++state.ids,word:'',gold:'',separator:true});
        return;
      }
      // Explicit comment headings round-trip as separator rows, never GOLD words.
      if(/^#(?:\s|$)/.test(raw)){
        rows.push({id:++state.ids,word:'',gold:'',separator:true,label:raw.slice(1).trim()});
        return;
      }
      let match = /^([^\t]+)\t+(.+)$/.exec(raw);
      if(!match)match = /^(\S+) {2,}(\S.*)$/.exec(raw);
      if(!match){rejected.push(i+1);return;}
      const word=match[1].trim(),gold=match[2].trim();
      if(!word || /\s/.test(word) || !gold){rejected.push(i+1);return;}
      if(rows.length===0 && /^word$/i.test(word) && /^(?:gold|pronunciation|phonemes|ipa)$/i.test(gold))return;
      rows.push({id:++state.ids,word,gold});
    });
    return {rows,rejected};
  }
  function snapshot(){return {rows:cloneRows(state.rows),selection:state.selection?{...state.selection}:null};}
  function commit(mutator){
    const before=snapshot();
    mutator();
    if(asTSV(before.rows)===asTSV(state.rows) && before.rows.map(r=>r.id).join(',')===state.rows.map(r=>r.id).join(','))return false;
    state.history.push(before);if(state.history.length>120)state.history.shift();
    state.future=[];state.exported=false;render();return true;
  }
  function undo(redo=false){
    const from=redo?state.future:state.history, to=redo?state.history:state.future;
    if(!from.length)return;
    to.push(snapshot());
    const previous=from.pop();state.rows=cloneRows(previous.rows);state.selection=previous.selection;
    state.exported=false;render();
    notify(redo?'Redid operation.':'Undid operation.');
  }
  function selectionBounds(){
    if(!state.selection || !state.rows.length)return null;
    const a=Math.max(0,Math.min(state.rows.length-1,state.selection.start));
    const b=Math.max(0,Math.min(state.rows.length-1,state.selection.end));
    return [Math.min(a,b),Math.max(a,b)];
  }
  const selectedRows = () => {const b=selectionBounds();return b?state.rows.slice(b[0],b[1]+1):[];};
  function notify(message){$('coStatus').textContent=message;}
  function safeMatch(source,query){return Boolean(query) && source.toLocaleLowerCase().includes(query.toLocaleLowerCase());}
  function match(row){
    if(row.separator)return false;
    const gr=$('coGrapheme').value.trim(),ph=$('coPhoneme').value.trim();
    if(!gr && !ph)return false;
    return (!gr||safeMatch(row.word,gr))&&(!ph||safeMatch(row.gold,ph));
  }
  function paintMatches(element,source,query,kind){
    const search=query.trim();
    if(!search){element.textContent=source;return;}
    const needle=search.toLocaleLowerCase(),lower=source.toLocaleLowerCase();
    let cursor=0,at;
    while((at=lower.indexOf(needle,cursor))!==-1){
      element.append(document.createTextNode(source.slice(cursor,at)));
      const mark=document.createElement('mark');mark.className='co-highlight-'+kind;
      mark.textContent=source.slice(at,at+search.length);element.append(mark);
      cursor=at+search.length;
    }
    element.append(document.createTextNode(source.slice(cursor)));
  }
  function updateToolbar(){
    const bounds=selectionBounds(),num=bounds?bounds[1]-bounds[0]+1:0;
    const grapheme=$('coGrapheme').value.trim(), phoneme=$('coPhoneme').value.trim();
    // Count each column independently. The combined total uses the Organizer's
    // existing AND semantics; no search filters or rows are changed by this UI.
    let graphemeCount=0,phonemeCount=0,combinedCount=0,separators=0;
    for(const row of state.rows){
      if(row.separator){separators++;continue;}
      const graphemeMatched=Boolean(grapheme)&&safeMatch(row.word,grapheme);
      const phonemeMatched=Boolean(phoneme)&&safeMatch(row.gold,phoneme);
      if(graphemeMatched)graphemeCount++;
      if(phonemeMatched)phonemeCount++;
      if((grapheme||phoneme)&&(!grapheme||graphemeMatched)&&(!phoneme||phonemeMatched))combinedCount++;
    }
    $('coGroup').disabled=!bounds||(!grapheme&&!phoneme);
    $('coUndo').disabled=!state.history.length;$('coRedo').disabled=!state.future.length;
    $('coRowCount').textContent=`${state.rows.length} rows · ${separators} separators`;
    $('coSelectedLineCount').textContent=String(num);
    $('coGraphemeMatchCount').textContent=grapheme?String(graphemeCount):'—';
    $('coPhonemeMatchCount').textContent=phoneme?String(phonemeCount):'—';
    $('coCombinedMatchCount').textContent=grapheme||phoneme?String(combinedCount):'—';
    $('coCombinedMatchLabel').textContent=grapheme&&phoneme?'Matching both':'Active matches';
  }
  function refreshSelection(){
    const b=selectionBounds();
    $('coRows').querySelectorAll('.co-row').forEach(el=>{
      const i=Number(el.dataset.index),yes=Boolean(b&&i>=b[0]&&i<=b[1]);
      el.classList.toggle('co-selected',yes);el.setAttribute('aria-selected',String(yes));
    });
    updateToolbar();
  }
  function render(){
    const list=$('coRows'), scroll=list.scrollTop, gr=$('coGrapheme').value,ph=$('coPhoneme').value;
    const fragment=document.createDocumentFragment();
    state.rows.forEach((r,i)=>{
      const el=document.createElement('div');el.className='co-row';el.dataset.index=String(i);
      if(r.separator)el.classList.add('co-separator');
      el.setAttribute('role','option');el.setAttribute('aria-label',r.separator?`${i+1}: ${r.label||'blank separator line'}`:`${i+1}: ${r.word}: ${r.gold}`);
      const grip=document.createElement('button');grip.type='button';grip.className='co-grip';grip.draggable=true;
      grip.textContent='⠿';grip.title='Drag to reorder this row or selected block';grip.setAttribute('aria-label',`Drag row ${i+1}`);
      const gutter=document.createElement('span');gutter.className='co-gutter';gutter.textContent=String(i+1);gutter.title='Press and drag to select consecutive rows';
      const word=document.createElement('span');word.className='co-word';
      const gold=document.createElement('span');gold.className='co-gold';
      if(r.separator){
        word.classList.add('co-separator-title');word.textContent=r.label||'';
        word.title='Double-click to edit this group heading';
        gold.textContent='';
      }else{
        paintMatches(word,r.word,gr,'grapheme');paintMatches(gold,r.gold,ph,'phoneme');
      }
      el.append(grip,gutter,word,gold);fragment.append(el);
    });
    list.replaceChildren(fragment);list.scrollTop=scroll;
    refreshSelection();
  }
  function refreshHighlights(){
    $('coRows').querySelectorAll('.co-row').forEach(el=>{
      const row=state.rows[Number(el.dataset.index)];
      const a=el.querySelector('.co-word'),b=el.querySelector('.co-gold');
      if(row.separator)return; // Keep heading text and an active inline editor intact.
      a.replaceChildren();b.replaceChildren();
      paintMatches(a,row.word,$('coGrapheme').value,'grapheme');
      paintMatches(b,row.gold,$('coPhoneme').value,'phoneme');
    });
    updateToolbar();
  }
  function groupMatches(){
    const bounds=selectionBounds();if(!bounds)return notify('Select a continuous block from the line-number gutter.');
    if(!$('coGrapheme').value.trim()&&!$('coPhoneme').value.trim())return;
    const [a,b]=bounds;
    // Blank separators are fixed boundaries. Never move cases across previously
    // established groups, even if the selected range spans several separators.
    const ordered=[];let segment=[];let total=0;
    const flush=()=>{
      const yes=segment.filter(match),no=segment.filter(row=>!match(row));
      total+=yes.length;ordered.push(...yes,...no);segment=[];
    };
    for(const row of state.rows.slice(a,b+1)){
      if(row.separator){flush();ordered.push(row);}else segment.push(row);
    }
    flush();
    if(!total)return notify('No matches in the selected block.');
    if(commit(()=>{state.rows.splice(a,b-a+1,...ordered);})){notify(`Grouped ${total} matches within lines ${a+1}–${b+1}; blank separators stayed in place.`);}
    else notify('Selected block is already grouped.');
  }
  function hideContextMenu(){
    const menu=$('coContextMenu');if(!menu)return;
    // Restore keyboard shortcuts to the organizer after a context action:
    // a hidden, previously focused menu button must not swallow Ctrl+Z.
    const focusWasInMenu=menu.contains(document.activeElement);
    menu.hidden=true;state.contextIndex=null;
    if(focusWasInMenu)$('coRows').focus({preventScroll:true});
  }
  function showContextMenu(index,x,y){
    const menu=$('coContextMenu'),dialog=$('caseOrganizerDialog');
    if(index<0||index>=state.rows.length)return;
    state.contextIndex=index;
    menu.hidden=false;
    const rect=menu.getBoundingClientRect(),bounds=dialog.getBoundingClientRect();
    const left=Math.max(bounds.left+6,Math.min(x,bounds.right-rect.width-6));
    const top=Math.max(bounds.top+6,Math.min(y,bounds.bottom-rect.height-6));
    menu.style.left=`${left}px`;menu.style.top=`${top}px`;
    const boundsSelection=selectionBounds();
    const selected=Boolean(boundsSelection&&index>=boundsSelection[0]&&index<=boundsSelection[1]);
    const n=selected?boundsSelection[1]-boundsSelection[0]+1:1;
    $('coCopyLine').textContent=n>1?`Copy ${n} lines`:'Copy line';
    $('coPasteLine').textContent=n>1?`Paste after ${n} lines`:'Paste line after';
    $('coDeleteLine').textContent=n>1?`Delete ${n} lines`:'Delete line';
    $('coMoveTop').textContent=n>1?`Move ${n} lines to top`:'Move line to top';
    $('coMoveBottom').textContent=n>1?`Move ${n} lines to bottom`:'Move line to bottom';
    const range=contextRange(index);
    $('coMoveTop').disabled=range[0]===0;
    $('coMoveBottom').disabled=range[1]===state.rows.length-1;
    $('coEditSeparator').hidden=!state.rows[index].separator;
    $('coInsertAbove').focus({preventScroll:true});
  }
  function insertBlank(above){
    const idx=state.contextIndex;
    if(idx===null||idx<0||idx>=state.rows.length)return hideContextMenu();
    const at=idx+(above?0:1);
    hideContextMenu();
    commit(()=>{
      state.rows.splice(at,0,{id:++state.ids,word:'',gold:'',separator:true});
      state.selection={start:at,end:at};
    });
    const row=$('coRows').querySelector(`.co-row[data-index="${at}"]`);
    row?.scrollIntoView({block:'nearest'});
    $('coRows').focus({preventScroll:true});
    notify(`Inserted blank separator at line ${at+1}. Undo with Ctrl+Z.`);
  }
  // The context target is a selected *block* only when the right-clicked row
  // belongs to it. Otherwise the command acts on that one row.
  function contextRange(index){
    if(index===null || index<0 || index>=state.rows.length)return null;
    const bounds=selectionBounds();
    return bounds && index>=bounds[0] && index<=bounds[1] ? bounds : [index,index];
  }
  async function contextCopy(){
    const range=contextRange(state.contextIndex);hideContextMenu();if(!range)return;
    const data=asTSV(state.rows.slice(range[0],range[1]+1));
    state.clipboard=data;
    const ok=await copyText(data);
    notify(ok?`Copied ${range[1]-range[0]+1} line(s).`:'Could not access clipboard. Try Ctrl+C.');
  }
  async function contextPaste(){
    const range=contextRange(state.contextIndex);hideContextMenu();if(!range)return;
    let raw='';
    try{if(navigator.clipboard?.readText)raw=await navigator.clipboard.readText();}catch(_){}
    if(!raw)raw=state.clipboard;
    if(!raw)return notify('Nothing to paste. Copy a row first or use Ctrl+V.');
    const parsed=parseTSV(raw);
    if(!parsed.rows.length || parsed.rejected.length){
      return notify('Clipboard must contain GOLD TSV lines or # section headings.');
    }
    const at=range[1]+1;
    commit(()=>{
      state.rows.splice(at,0,...parsed.rows);
      state.selection={start:at,end:at+parsed.rows.length-1};
    });
    $('coRows').focus({preventScroll:true});
    notify(`Pasted ${parsed.rows.length} row(s) after line ${at}.`);
  }
  function contextDelete(){
    const range=contextRange(state.contextIndex);hideContextMenu();if(!range)return;
    commit(()=>{
      state.rows.splice(range[0],range[1]-range[0]+1);
      state.selection=null;
    });
    $('coRows').focus({preventScroll:true});
    notify(`Deleted ${range[1]-range[0]+1} row(s). Undo with Ctrl+Z.`);
  }
  function contextMove(toTop){
    // Resolve range BEFORE hiding the menu, which resets contextIndex.
    const range=contextRange(state.contextIndex);
    hideContextMenu();
    if(!range)return;
    const [first,last]=range, count=last-first+1;
    if((toTop && first===0)||(!toTop && last===state.rows.length-1)){
      return notify(`Selected ${count} line(s) are already at the ${toTop?'top':'bottom'}.`);
    }
    const start=toTop?0:state.rows.length-count;
    const changed=commit(()=>{
      const moved=state.rows.splice(first,count);
      state.rows.splice(start,0,...moved);
      state.selection={start,end:start+count-1};
    });
    if(!changed)return;
    const list=$('coRows');
    // Show the destination inside the Organizer only, not in the page behind it.
    list.scrollTop=toTop?0:list.scrollHeight;
    list.focus({preventScroll:true});
    notify(`Moved ${count} line(s) to the ${toTop?'top':'bottom'}. Undo with Ctrl+Z.`);
  }
  function editSeparator(index){
    const row=state.rows[index];if(!row?.separator)return;
    const el=$('coRows').querySelector(`.co-row[data-index="${index}"]`);
    if(!el||el.querySelector('.co-heading-input'))return;
    const field=el.querySelector('.co-word');
    const input=document.createElement('input');input.className='co-heading-input';
    input.type='text';input.value=row.label||'';
    input.placeholder='Group heading (e.g. ou → aʊ)';
    input.setAttribute('aria-label',`Heading for separator at line ${index+1}`);
    field.replaceChildren(input);input.focus();input.select();
    let finished=false;
    const finish=save=>{
      if(finished)return;finished=true;
      const label=input.value.trim().replace(/[\r\n]/g,' ');
      if(save && label!==(row.label||'')){
        commit(()=>{row.label=label;});
        notify(label?`Updated group heading at line ${index+1}.`:`Cleared heading at line ${index+1}.`);
      }else{
        field.textContent=row.label||''; // Escape or unchanged: no history step.
      }
    };
    input.addEventListener('keydown',e=>{
      if(e.key==='Enter'){e.preventDefault();e.stopPropagation();finish(true);$('coRows').focus({preventScroll:true});}
      else if(e.key==='Escape'){e.preventDefault();e.stopPropagation();finish(false);$('coRows').focus({preventScroll:true});}
    });
    input.addEventListener('blur',()=>finish(true));
  }
  function contextEditSeparator(){
    const idx=state.contextIndex;hideContextMenu();editSeparator(idx);
  }
  function selectionField(){
    const selection=window.getSelection();
    if(!selection || selection.isCollapsed || !selection.toString().trim())return null;
    const dialog=$('caseOrganizerDialog');
    const parent=n=>n?.nodeType===1?n:n?.parentElement;
    const start=parent(selection.anchorNode),end=parent(selection.focusNode);
    if(!dialog.contains(start)||!dialog.contains(end))return null;
    for(const [selector,id] of [['.co-word','coGrapheme'],['.co-gold','coPhoneme']]){
      const a=start.closest(selector),b=end.closest(selector);
      if(a && a===b && !a.closest('.co-separator'))return {id,value:selection.toString().trim()};
    }
    return null;
  }
  function focusSearchFromSelection(){
    const found=selectionField();
    const id=found?.id||((document.activeElement?.id==='coPhoneme'||document.activeElement?.id==='coGrapheme')
      ?document.activeElement.id:state.lastSearchField);
    const field=$(id)||$('coGrapheme');
    if(found){
      field.value=found.value;
      window.getSelection()?.removeAllRanges();
      field.dispatchEvent(new Event('input',{bubbles:true}));
    }
    state.lastSearchField=id;field.focus({preventScroll:true});
    field.setSelectionRange(field.value.length,field.value.length);
  }
  function importRows(){
    const parsed=parseTSV($('coImportText').value);
    if(parsed.rejected.length){notify(`Invalid TSV at line(s) ${parsed.rejected.slice(0,8).join(', ')}. Correct the input; nothing was imported.`);return;}
    if(!parsed.rows.some(row=>!row.separator)){notify('Paste at least one line: word TAB pronunciation.');return;}
    if(state.rows.length && !window.confirm('Replace all organizer rows with the pasted examples? Your previous work will be lost.'))return;
    state.rows=parsed.rows;state.original=cloneRows(parsed.rows);state.selection=null;
    state.history=[];state.future=[];state.exported=false;
    $('coImport').hidden=true;$('coWorkspace').hidden=false;$('coImportBack').hidden=false;
    $('coRows').scrollTop=0;render();notify(`Loaded ${state.rows.filter(row=>!row.separator).length} GOLD examples. Select rows by dragging their line numbers.`);
    $('coRows').focus({preventScroll:true});
  }
  function clearAll(){
    if(!state.rows.length)return;
    // Closing the dialog is non-destructive. Only this explicitly confirmed action
    // clears in-memory work; neither action touches any project files.
    if(!window.confirm('Clear ALL examples and edits from G2P Case Organizer?\n\nThis removes every row, blank separator and undo/redo step. It cannot be undone.\n\nYour SweetG2P project files will not be affected.'))return;
    if(state.scrollFrame)cancelAnimationFrame(state.scrollFrame);
    state.rows=[];state.original=[];state.ids=0;state.selection=null;state.clipboard='';
    state.history=[];state.future=[];state.exported=true;
    state.pointer=null;state.scrollFrame=0;state.dragIds=[];state.drop=null;
    hideContextMenu();
    $('coImportText').value='';
    $('coGrapheme').value='';$('coPhoneme').value='';
    $('coRows').scrollTop=0;render();
    $('coImportBack').hidden=true;
    $('coWorkspace').hidden=true;$('coImport').hidden=false;
    notify('Organizer cleared. Paste GOLD examples to begin again.');
    $('coImportText').focus({preventScroll:true});
  }
  function resetOriginal(){
    if(!state.original.length)return;
    if(!window.confirm('Restore imported rows and their original order? You can undo this operation.'))return;
    if(commit(()=>{state.rows=cloneRows(state.original);state.selection=null;}))notify('Restored all original imported rows.');
  }
  async function copyText(content){
    try {
      if(navigator.clipboard?.writeText){await navigator.clipboard.writeText(content);return true;}
      const focus=document.activeElement,box=document.createElement('textarea');box.value=content;
      box.style.cssText='position:fixed;top:0;left:-9999px';document.body.append(box);box.select();
      const ok=document.execCommand('copy');box.remove();focus?.focus?.({preventScroll:true});return ok;
    }catch(_){return false;}
  }
  async function copyAll(){
    if(!state.rows.length)return;
    const data=asTSV(state.rows);
    if(await copyText(data)){state.clipboard=data;state.exported=true;notify(`Copied all ${state.rows.length} rows as TSV.`);}
    else notify('Clipboard not available. Select rows and use Ctrl+C.');
  }
  function pasteRows(value){
    const parsed=parseTSV(value);
    if(!parsed.rows.length || parsed.rejected.length){notify('Paste expects TSV lines: word TAB pronunciation. No rows were changed.');return false;}
    const b=selectionBounds(),at=b?b[1]+1:state.rows.length;
    commit(()=>{
      state.rows.splice(at,0,...parsed.rows);state.selection={start:at,end:at+parsed.rows.length-1};
    });
    notify(`Pasted ${parsed.rows.length} row(s) after line ${at}.`);return true;
  }
  function removeSelected(cut=false){
    const b=selectionBounds();if(!b)return;
    const chosen=selectedRows();
    commit(()=>{state.rows.splice(b[0],b[1]-b[0]+1);state.selection=null;});
    notify(`${cut?'Cut':'Deleted'} ${chosen.length} row(s).`);
  }
  function selectionTextInOrganizer(){
    const s=window.getSelection();if(!s || s.isCollapsed || !s.toString())return false;
    const node=s.anchorNode, end=s.focusNode;
    return $('caseOrganizerDialog').contains(node?.nodeType===1?node:node?.parentNode)
      && $('caseOrganizerDialog').contains(end?.nodeType===1?end:end?.parentNode);
  }
  function rowAt(y){
    const list=$('coRows'),bounds=list.getBoundingClientRect();
    const clamped=Math.max(bounds.top+2,Math.min(bounds.bottom-2,y));
    const el=document.elementFromPoint(bounds.left+Math.min(75,bounds.width/2),clamped)?.closest('.co-row');
    if(el && list.contains(el))return Number(el.dataset.index);
    return y<=bounds.top?0:state.rows.length-1;
  }
  function moveSelection(y){
    if(!state.pointer)return;
    const pointer=state.pointer;
    pointer.y=y;
    const next=rowAt(y);
    // A short click toggles a selection; dragging selects a continuous range.
    // The threshold prevents tiny mouse movements from becoming accidental drags.
    if(next!==pointer.startIndex || Math.abs(y-pointer.startY)>5)pointer.dragged=true;
    if(pointer.dragged){
      if(next!==state.selection?.end){state.selection.end=next;refreshSelection();}
      // Start (or resume) autoscroll only after a real drag begins.
      if(!state.scrollFrame)state.scrollFrame=requestAnimationFrame(scrollStep);
    }
  }
  function scrollStep(){
    state.scrollFrame=0;
    if(!state.pointer)return;
    if(!state.pointer.dragged)return; // Do not autoscroll a held single click.
    const list=$('coRows'),bounds=list.getBoundingClientRect(),y=state.pointer.y;
    const margin=28;
    const amount=y<bounds.top+margin?-21:y>bounds.bottom-margin?21:0;
    if(amount){list.scrollTop+=amount;moveSelection(y);}
  }
  function clearDragClasses(){
    $('coRows').querySelectorAll('.co-row').forEach(r=>r.classList.remove('co-drop-before','co-drop-after'));
  }
  function onDrop(e){
    if(!state.dragIds.length)return;
    e.preventDefault();
    const target=state.drop;
    clearDragClasses();
    const ids=new Set(state.dragIds);state.dragIds=[];state.drop=null;
    if(target===null)return;
    const insertAt=target;
    const toMove=state.rows.filter(r=>ids.has(r.id));
    const countBefore=state.rows.slice(0,insertAt).filter(r=>ids.has(r.id)).length;
    const adjusted=insertAt-countBefore;
    const remaining=state.rows.filter(r=>!ids.has(r.id));
    const prevIdx=state.rows.findIndex(r=>ids.has(r.id));
    if(commit(()=>{
      remaining.splice(adjusted,0,...toMove);state.rows=remaining;
      state.selection={start:adjusted,end:adjusted+toMove.length-1};
    }))notify(`Moved ${toMove.length} row(s) from line ${prevIdx+1}.`);
  }
  function requestClose(){
    if(state.rows.length&&!state.exported&&!window.confirm('The organizer is temporary. Close without copying all the TSV rows?'))return;
    $('caseOrganizerDialog').close();
  }
  function onShortcut(e){
    const mod=e.ctrlKey||e.metaKey,key=e.key.toLowerCase();
    const target=e.target;
    if(mod && key==='f' && !e.altKey){
      e.preventDefault();e.stopPropagation();focusSearchFromSelection();return;
    }
    // Native editing inside queries, import or inline group-heading input.
    if(target.closest?.('input,textarea') || target.isContentEditable)return;
    if(!mod && !['Delete','Backspace'].includes(e.key))return;
    if(mod&&key==='z'){e.preventDefault();e.stopPropagation();undo(Boolean(e.shiftKey));return;}
    if(mod&&key==='y'){e.preventDefault();e.stopPropagation();undo(true);return;}
    if(mod&&key==='a'){e.preventDefault();e.stopPropagation();window.getSelection()?.removeAllRanges();if(state.rows.length){state.selection={start:0,end:state.rows.length-1};refreshSelection();}return;}
    if(!selectionTextInOrganizer() && mod&&(key==='c'||key==='x')){
      const selected=selectedRows();if(!selected.length)return;
      // clipboard event copies selected rows; cutting then deletes in cut event.
      return;
    }
    if(!selectionTextInOrganizer() && (e.key==='Delete'||e.key==='Backspace') && selectedRows().length){e.preventDefault();e.stopPropagation();removeSelected();}
  }
  function init(){
    const dialog=$('caseOrganizerDialog');
    if(!dialog)return;
    $('openCaseOrganizer').addEventListener('click',()=>{
      document.querySelectorAll('.app-menu[open]').forEach(m=>m.open=false);
      dialog.showModal();
      (state.rows.length?$('coRows'):$('coImportText')).focus({preventScroll:true});
    });
    $('coClose').addEventListener('click',requestClose);
    dialog.addEventListener('cancel',e=>{e.preventDefault();requestClose();});
    dialog.addEventListener('keydown',e=>{
      if(e.key==='Escape' && !$('coContextMenu').hidden){e.preventDefault();e.stopPropagation();hideContextMenu();return;}
      if((e.ctrlKey||e.metaKey)&&e.key==='Enter'&&document.activeElement===$('coImportText')){
        e.preventDefault();e.stopPropagation();importRows();return;
      }
      if(e.key==='Escape'){e.preventDefault();e.stopPropagation();requestClose();return;}
      onShortcut(e);
      // The organizer owns Ctrl+Z/Y/F while open, even when rows remain selected.
      // Never let the main editor intercept them after the organizer handles them.
      if((e.ctrlKey||e.metaKey)&&['s','f','g','z','y'].includes(e.key.toLowerCase()))e.stopPropagation();
    });
    $('coLoad').addEventListener('click',importRows);
    $('coImportBack').addEventListener('click',()=>{$('coImport').hidden=true;$('coWorkspace').hidden=false;$('coRows').focus({preventScroll:true});});
    $('coGrapheme').addEventListener('input',refreshHighlights);
    $('coPhoneme').addEventListener('input',refreshHighlights);
    for(const id of ['coGrapheme','coPhoneme'])$(id).addEventListener('focus',()=>{state.lastSearchField=id;});
    $('coGroup').addEventListener('click',groupMatches);
    $('coUndo').addEventListener('click',()=>undo());
    $('coRedo').addEventListener('click',()=>undo(true));
    $('coReset').addEventListener('click',resetOriginal);
    $('coClearAll').addEventListener('click',clearAll);
    $('coCopyAll').addEventListener('click',copyAll);
    $('coCopyLine').addEventListener('click',contextCopy);
    $('coPasteLine').addEventListener('click',contextPaste);
    $('coDeleteLine').addEventListener('click',contextDelete);
    $('coMoveTop').addEventListener('click',()=>contextMove(true));
    $('coMoveBottom').addEventListener('click',()=>contextMove(false));
    $('coEditSeparator').addEventListener('click',contextEditSeparator);
    $('coInsertAbove').addEventListener('click',()=>insertBlank(true));
    $('coInsertBelow').addEventListener('click',()=>insertBlank(false));
    $('coAddMore').addEventListener('click',()=>{
      $('coImportBack').hidden=false;$('coImport').hidden=false;$('coWorkspace').hidden=true;
      $('coImportText').focus();notify('Paste replacement examples, then click Load examples.');
    });
    const list=$('coRows');
    list.addEventListener('dblclick',e=>{
      if(e.target.closest('.co-grip,.co-gutter,.co-heading-input'))return;
      const line=e.target.closest('.co-row');
      if(line&&list.contains(line)){
        const idx=Number(line.dataset.index);
        if(state.rows[idx]?.separator){e.preventDefault();editSeparator(idx);}
      }
    });
    list.addEventListener('contextmenu',e=>{
      const row=e.target.closest('.co-row');
      if(!row||!list.contains(row))return;
      e.preventDefault();showContextMenu(Number(row.dataset.index),e.clientX,e.clientY);
    });
    dialog.addEventListener('pointerdown',e=>{
      if(!$('coContextMenu').hidden && !$('coContextMenu').contains(e.target))hideContextMenu();
    },true);
    list.addEventListener('scroll',hideContextMenu);
    list.addEventListener('pointerdown',e=>{
      const gutter=e.target.closest('.co-gutter');if(!gutter || e.button!==0)return;
      const row=gutter.closest('.co-row');if(!row)return;
      e.preventDefault();window.getSelection()?.removeAllRanges();
      const idx=Number(row.dataset.index);
      const previousBounds=selectionBounds();
      const wasSelected=Boolean(previousBounds && idx>=previousBounds[0] && idx<=previousBounds[1]);
      const previousSelection=state.selection?{...state.selection}:null;
      state.selection={start:idx,end:idx};
      state.pointer={id:e.pointerId,y:e.clientY,startY:e.clientY,startIndex:idx,wasSelected,dragged:false,
        previousSelection};
      list.setPointerCapture(e.pointerId);list.focus({preventScroll:true});refreshSelection();
      if(state.scrollFrame)cancelAnimationFrame(state.scrollFrame);
      state.scrollFrame=0;
    });
    list.addEventListener('pointermove',e=>{if(state.pointer&&e.pointerId===state.pointer.id)moveSelection(e.clientY);});
    function finish(e){
      if(!state.pointer||e.pointerId!==state.pointer.id)return;
      const pointer=state.pointer;
      if(e.type==='pointerup')moveSelection(e.clientY);
      if(list.hasPointerCapture(e.pointerId))list.releasePointerCapture(e.pointerId);
      state.pointer=null;
      if(state.scrollFrame)cancelAnimationFrame(state.scrollFrame);state.scrollFrame=0;
      if(e.type==='pointercancel')state.selection=pointer.previousSelection;
      else if(!pointer.dragged && pointer.wasSelected){
        // Clicking any already-selected line clears the entire contiguous block;
        // clicking a non-selected line selects only that line.
        state.selection=null;
      }
      refreshSelection();
    }
    list.addEventListener('pointerup',finish);list.addEventListener('pointercancel',finish);
    list.addEventListener('dragstart',e=>{
      const grip=e.target.closest('.co-grip');if(!grip){e.preventDefault();return;}
      window.getSelection()?.removeAllRanges();
      const i=Number(grip.closest('.co-row').dataset.index),b=selectionBounds();
      if(!b || i<b[0] || i>b[1]){state.selection={start:i,end:i};refreshSelection();}
      state.dragIds=selectedRows().map(r=>r.id);
      e.dataTransfer.effectAllowed='move';e.dataTransfer.setData('text/plain',asTSV(selectedRows()));
    });
    list.addEventListener('dragover',e=>{
      if(!state.dragIds.length)return;
      e.preventDefault();e.dataTransfer.dropEffect='move';
      const target=e.target.closest('.co-row');if(!target)return;
      const bounds=target.getBoundingClientRect();
      const after=e.clientY>bounds.top+bounds.height/2;
      state.drop=Number(target.dataset.index)+(after?1:0);
      clearDragClasses();target.classList.add(after?'co-drop-after':'co-drop-before');
      const lr=list.getBoundingClientRect();
      if(e.clientY>lr.bottom-28)list.scrollTop+=16;else if(e.clientY<lr.top+28)list.scrollTop-=16;
    });
    list.addEventListener('drop',onDrop);
    list.addEventListener('dragend',()=>{state.dragIds=[];state.drop=null;clearDragClasses();});
    dialog.addEventListener('copy',e=>{
      if(e.target.closest?.('input,textarea')||selectionTextInOrganizer())return;
      const selected=selectedRows();if(!selected.length)return;
      const content=asTSV(selected);state.clipboard=content;
      e.clipboardData.setData('text/plain',content);e.preventDefault();
      notify(`Copied ${selected.length} selected row(s).`);
    });
    dialog.addEventListener('cut',e=>{
      if(e.target.closest?.('input,textarea')||selectionTextInOrganizer())return;
      const selected=selectedRows();if(!selected.length)return;
      const content=asTSV(selected);state.clipboard=content;
      e.clipboardData.setData('text/plain',content);e.preventDefault();removeSelected(true);
    });
    dialog.addEventListener('paste',e=>{
      if(e.target.closest?.('input,textarea'))return;
      const raw=e.clipboardData?.getData('text/plain');
      if(!raw)return;
      const parsed=parseTSV(raw);
      if(!parsed.rows.length || parsed.rejected.length){notify('Not valid GOLD TSV: word TAB pronunciation.');return;}
      e.preventDefault();pasteRows(raw);
    });
    window.SweetG2PCaseOrganizer={parseTSV,open:()=>{$('openCaseOrganizer').click();},getRows:()=>cloneRows(state.rows)};
  }
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',init,{once:true});else init();
})();
