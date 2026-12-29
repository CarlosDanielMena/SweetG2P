/* SweetG2P Preview 0.2.48 — per-project floating research notebook.
 * Hotfix 066C: keep Notes inside the SweetG2P tab, not in an OS-level
 * always-on-top Document Picture-in-Picture window. Draggable/resizable,
 * non-modal and visible above the workspace but below application dialogs.
 * Hotfix 066Y: resize from all four sides and four corners; dock/float the
 * exact same textarea within the central editor, keeping drafts and caret.
 * Window geometry, font zoom, and explicit dock/float preference are local-only.
 * The source of truth is always project/Notes.txt, saved through localhost.
 */
(() => {
  'use strict';
  const n = {
    project:null, sha:null, buffer:'', revision:0, savedRevision:0,
    savePromise:null, timer:null, fallback:null, doc:null,
    editor:null, status:null, gutter:null, highlights:null, lineCount:0, zoom:100, query:'', match:-1, matches:[],
    busy:false, hasError:false, openPromise:null, observer:null, mode:'floating', floatingRect:null, previousActiveTree:null, replaceOpen:false,goLine:null,lastFocused:false,
  };
  const $ = (id) => n.doc?.getElementById(id);
  const dirty = () => n.revision !== n.savedRevision;
  const projectStorageKey = (suffix,project=n.project) => 'SweetG2P.Notes.'+suffix+'.'+project;
  const status = (message,bad=false) => {
    if(n.status){n.status.textContent=message;n.status.classList.toggle('rn-error',bad);}
  };
  const notify = (message) => {
    const toast=document.getElementById('toast');
    if(toast){toast.textContent=message;toast.className='toast error';toast.style.display='block';}
  };
  async function request(method,body){
    const response=await fetch('/api/notes',{method,headers:body?{'Content-Type':'application/json'}:{},body:body?JSON.stringify(body):undefined});
    let data={};try{data=await response.json();}catch(_){/* error fallback */}
    if(!response.ok)throw new Error(data.detail||'Notes request failed ('+response.status+').');
    return data;
  }
  function schedule(){
    clearTimeout(n.timer);n.timer=setTimeout(()=>{void flush();},700);
  }
  async function flush(){
    clearTimeout(n.timer);n.timer=null;
    if(n.savePromise){try{await n.savePromise;}catch(_){/* status below */}}
    if(!dirty())return true;
    if(!n.sha || !n.project){status('Not ready to save',true);return false;}
    const revision=n.revision,content=n.buffer,project=n.project,sha=n.sha;
    status('Saving…');
    const running=request('PUT',{project,expected_sha:sha,content});
    n.savePromise=running;
    try{
      const reply=await running;
      if(reply.project!==n.project)throw new Error('Project changed during save.');
      n.sha=reply.sha;n.savedRevision=revision;n.hasError=false;
      status(dirty()?'Saving changes…':'Saved');
    }catch(error){
      n.hasError=true;
      status('Not saved — '+error.message,true);
      n.savePromise=null;
      return false;
    }finally{
      if(n.savePromise===running)n.savePromise=null;
    }
    if(dirty())return flush();
    return true;
  }
  // Match the central editor: Ctrl+F prefills from a source selection, while
  // the search field retains focus and matching text is visibly highlighted.
  const escapeText = (value) => String(value).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const decodeQuery = (value) => value.replace(/\\([nt])/g,(_,ch)=>ch==='n'?'\n':'\t');
  function selectionQuery(){
    if(!n.editor)return null;
    const source=n.editor, start=source.selectionStart, end=source.selectionEnd;
    if(end<=start)return null;
    const selected=source.value.slice(start,end);
    if(selected.length>500 || selected.includes('\0'))return null;
    return selected.replace(/\t/g,'\\t').replace(/\n/g,'\\n');
  }
  function find(show=true,replace=false){
    const bar=$('rnFindBar');if(!bar)return;
    if(show){
      // Capture selection BEFORE moving focus from the textarea to Find.
      if(n.goLine?.visible())n.goLine.close('cancel');
      n.replaceOpen=replace;
      $('rnReplaceControls').hidden=!replace;
      // A new Ctrl+H ALWAYS starts in ordinary plain-text mode.
      const selected=selectionQuery();
      if(selected!==null){n.query=selected;n.match=-1;}
      bar.hidden=false;
      const input=$('rnFind');input.value=n.query;
      refreshMatches(true);
      input.focus();input.select();
    }else{
      bar.hidden=true;n.matches=[];n.match=-1;n.replaceOpen=false;$('rnReplaceControls').hidden=true;drawHighlights();
      n.editor?.focus({preventScroll:true});
    }
  }
  function drawHighlights(){
    if(!n.highlights||!n.editor)return;
    const text=n.editor.value;
    if($('rnFindBar')?.hidden || !n.matches.length){
      n.highlights.textContent='';syncLineScroll();return;
    }
    const length=decodeQuery(n.query).length;
    let html='',last=0;
    n.matches.forEach((offset,index)=>{
      html+=escapeText(text.slice(last,offset));
      html+='<mark class="rn-search-match'+(index===n.match?' current':'')+'">'+escapeText(text.slice(offset,offset+length))+'</mark>';
      last=offset+length;
    });
    html+=escapeText(text.slice(last));
    // Trailing line breaks stay visible in the mirror when the textarea scrolls.
    n.highlights.innerHTML=html+'\n';
    syncLineScroll();
  }
  function revealMatch(offset){
    const editor=n.editor;if(!editor)return;
    const content=editor.value;
    const lineStart=content.lastIndexOf('\n',Math.max(0,offset-1))+1;
    const before=content.slice(0,offset);
    const line=before.split('\n').length-1;
    const style=getComputedStyle(editor);
    const height=parseFloat(style.lineHeight)||22;
    const top=(parseFloat(style.paddingTop)||0)+line*height;
    if(top<editor.scrollTop+height)editor.scrollTop=Math.max(0,top-height);
    else if(top+height>editor.scrollTop+editor.clientHeight-height)
      editor.scrollTop=Math.max(0,top-editor.clientHeight+2*height);
    // Use the same monospaced font and tab size as the main source editor.
    const measure=editor.ownerDocument.createElement('canvas').getContext('2d');
    measure.font=style.font;
    const cell=measure.measureText('M').width;
    const tabSize=4;
    let columns=0;
    for(const character of content.slice(lineStart,offset))columns+=character==='\t'?tabSize-columns%tabSize:1;
    const left=(parseFloat(style.paddingLeft)||0)+columns*cell;
    if(left<editor.scrollLeft+cell)editor.scrollLeft=Math.max(0,left-cell);
    else if(left>editor.scrollLeft+editor.clientWidth-3*cell)
      editor.scrollLeft=Math.max(0,left-editor.clientWidth+4*cell);
    syncLineScroll();
  }
  function refreshMatches(fromCursor=false, scrollToMatch=true){
    const input=$('rnFind'), count=$('rnFindCount');
    if(!n.editor||!input||!count)return;
    n.query=input.value;
    const source=n.editor.value;
    const needle=decodeQuery(n.query);
    n.matches=[];
    if(needle){
      // Match positions are UTF-16 offsets, exactly as textarea selections are.
      const folded=source.toLocaleLowerCase(), target=needle.toLocaleLowerCase();
      if(folded.length===source.length && target.length===needle.length){
        let offset=0, index;
        while((index=folded.indexOf(target,offset))!==-1){
          n.matches.push(index);offset=index+Math.max(needle.length,1);
        }
      }else{
        // Unicode case folds can change string length. RegExp indices keep the
        // original source offsets, so overlays never drift on such text.
        const literal=needle.replace(/[.*+?^${}()|[\]\\]/g,'\\$&');
        const regex=new RegExp(literal,'giu');
        let result;while((result=regex.exec(source))!==null){
          n.matches.push(result.index);
          if(!result[0].length)regex.lastIndex++;
        }
      }
    }
    if(!n.matches.length){n.match=-1;count.textContent='0 matches';drawHighlights();return;}
    if(fromCursor || n.match<0 || n.match>=n.matches.length){
      const start=n.editor.selectionStart;
      const index=n.matches.findIndex(i=>i>=start);
      n.match=index>=0?index:0;
    }
    count.textContent=(n.match+1)+' / '+n.matches.length;
    // Scrolling to a search match is appropriate for a *search action*, but
    // never for a keystroke in the notes editor (especially Enter). During
    // editing, keep the native caret/viewport and update highlights in place.
    if(scrollToMatch)revealMatch(n.matches[n.match]);
    drawHighlights();
  }
  function updateMatch(goNext=true,backwards=false){
    if(!$('rnFind')||!n.editor)return;
    if(!n.matches.length){refreshMatches(true);return;}
    if(goNext)n.match=(n.match+(backwards?-1:1)+n.matches.length)%n.matches.length;
    const needle=decodeQuery(n.query),point=n.matches[n.match];
    n.editor.setSelectionRange(point,point+needle.length);
    updateEditorStatus();
    const count=$('rnFindCount');if(count)count.textContent=(n.match+1)+' / '+n.matches.length;
    revealMatch(point);drawHighlights();
  }
  function setZoom(value){
    n.zoom=Math.max(80,Math.min(200,Math.round(value/10)*10));
    const label=$('rnZoom');if(label)label.textContent=n.zoom+'%';
    const root=$('rnRoot');if(root)root.style.setProperty('--rn-font-size',(13.5*n.zoom/100)+'px');
    syncLineScroll();drawHighlights();
    try{localStorage.setItem(projectStorageKey('zoom'),String(n.zoom));}catch(_){/* no storage permission */}
  }
  // No line numbers are written to Notes.txt. The gutter is presentation only.
  function updateEditorStatus(){
    window.SweetEditorStatus?.update(n.editor,$('rnCursorPosition'),$('rnSelectedLines'));
  }
  function renderLineNumbers(){
    if(!n.editor||!n.gutter)return;
    const lines=n.editor.value.split('\n').length;
    if(lines!==n.lineCount){
      n.lineCount=lines;
      n.gutter.textContent=Array.from({length:lines},(_,i)=>String(i+1)).join('\n');
    }
    syncLineScroll();
    updateEditorStatus();
  }
  function syncLineScroll(){
    if(n.editor&&n.gutter)n.gutter.scrollTop=n.editor.scrollTop;
    if(n.editor&&n.highlights){n.highlights.scrollTop=n.editor.scrollTop;n.highlights.scrollLeft=n.editor.scrollLeft;}
  }
  function markup(){
    return `<div class="rn-shell" id="rnRoot">
      <header class="rn-header" id="rnDragHandle"><div class="rn-identity"><span class="rn-book">▤</span><div><strong>Notes.txt</strong><small>Research notes · Current project</small></div></div><div class="rn-window-actions"><button id="rnDockToggle" type="button" class="rn-dock-toggle" title="Move Notes.txt into the center editor" aria-label="Dock notes in central editor">Dock in editor</button><button id="rnClose" type="button" class="rn-icon" title="Close notes window" aria-label="Close notes">×</button></div></header>
      <div class="rn-tools"><div class="rn-zoom" aria-label="Notes font zoom"><button type="button" id="rnZoomOut" title="Smaller text">A−</button><button type="button" id="rnZoom" title="Reset zoom">100%</button><button type="button" id="rnZoomIn" title="Larger text">A+</button></div><div class="rn-actions"><button type="button" id="rnFindToggle" class="rn-find-button">⌕ Find</button><button type="button" id="rnReplaceToggle" class="rn-find-button" title="Find and Replace (Ctrl+H)">Replace</button><button type="button" id="rnSaveButton" class="rn-save-button" title="Save Notes.txt (Ctrl+S)">Save</button></div></div>
      <div class="rn-findbar" id="rnFindBar" hidden><input type="search" id="rnFind" placeholder="Find in notes…" aria-label="Find in research notes"><span id="rnFindCount">0 matches</span><button type="button" id="rnPrev" title="Previous match" aria-label="Previous match">↑</button><button type="button" id="rnNext" title="Next match" aria-label="Next match">↓</button><button type="button" id="rnFindClose" aria-label="Close search" title="Close search">×</button>
      <div id="rnReplaceControls" class="rn-replace-controls" hidden><label for="rnReplaceWith">Replace with</label><input type="text" id="rnReplaceWith" autocomplete="off" spellcheck="false" aria-label="Replacement text"><span class="rn-plain-label">Plain text</span><button type="button" id="rnReplaceOne">Replace</button><button type="button" id="rnReplaceAll">Replace All…</button></div></div>
      <div class="rn-editor-frame"><pre id="rnLineNumbers" class="rn-line-numbers" aria-hidden="true">1</pre><div class="rn-text-wrap"><pre id="rnHighlights" class="rn-highlights" aria-hidden="true"></pre><div id="rnGoLineHighlight" class="go-line-highlight" hidden></div><div id="rnGoLineBar" class="go-line-box" hidden><label for="rnGoLineInput">Go to line</label><input id="rnGoLineInput" type="text" inputmode="numeric" autocomplete="off" aria-label="Notes line number"><span id="rnGoLineStatus"></span><button id="rnGoLineClose" type="button" aria-label="Cancel go to line">×</button></div><textarea id="rnEditor" spellcheck="false" wrap="off" aria-label="Research notes, plain UTF-8 text" placeholder="Collect observations, examples and hypotheses here…"></textarea></div></div>
      <footer class="rn-footer"><span id="rnSaveStatus" role="status">Opening notes…</span><div class="rn-cursor-status" aria-label="Notes cursor position and selected lines"><span id="rnCursorPosition">Ln 1, Col 1</span><span id="rnSelectedLines">Sel: 0 lines</span></div><span class="rn-encoding">UTF-8 · INS</span></footer>
    </div>`;
  }
  const resizeEdges = ['n','ne','e','se','s','sw','w','nw'];
  function addResizeHandles(root){
    for(const edge of resizeEdges){
      const handle=document.createElement('div');
      handle.className='rn-resize-edge rn-resize-'+edge;
      handle.dataset.edge=edge;
      handle.title='Drag to resize Notes.txt';
      handle.setAttribute('role','separator');
      handle.setAttribute('aria-label','Resize notes from the '+edge+' edge');
      root.appendChild(handle);
    }
  }
  // 066AF: Mode is a per-project user preference; automatic file switches
  // never change it. Existing projects without a preference default to docked.
  function preferredMode(){
    try{return localStorage.getItem(projectStorageKey('mode'))==='floating'?'floating':'docked';}
    catch(_){return 'docked';}
  }
  function rememberMode(){
    try{localStorage.setItem(projectStorageKey('mode'),n.mode);}catch(_){/* optional */}
  }
  function clearWindow(){
    if(n.mode==='docked')restoreEditorPanel();
    n.mode='floating';n.floatingRect=null;
    if(n.observer){n.observer.disconnect();n.observer=null;}
    if(n.stopCursorObserver){n.stopCursorObserver();n.stopCursorObserver=null;}
    n.editor=null;n.status=null;n.gutter=null;n.highlights=null;n.lineCount=0;n.doc=null;
    if(n.fallback){n.fallback.remove();n.fallback=null;}
  }
  async function close(){
    if(!(await flush())){notify('Notes.txt could not be saved. Resolve the save error before closing.');return false;}
    clearWindow();return true;
  }
  function persistGeometry(){
    if(!n.fallback || n.mode!=='floating')return;
    const r=n.fallback.getBoundingClientRect();
    try{localStorage.setItem(projectStorageKey('geometry'),JSON.stringify({left:r.left,top:r.top,width:r.width,height:r.height}));}catch(_){/* optional */}
  }
  function enableDrag(handle){
    if(!n.fallback)return;
    handle.title='Drag to move the notes window';
    handle.addEventListener('pointerdown',e=>{
      if(n.mode!=='floating'||e.button!==0||e.target.closest('button'))return;
      const r=n.fallback.getBoundingClientRect(),x=e.clientX,y=e.clientY;
      n.fallback.style.left=r.left+'px';n.fallback.style.top=r.top+'px';
      n.fallback.style.right='auto';n.fallback.style.bottom='auto';
      handle.setPointerCapture(e.pointerId);
      const move=m=>{
        n.fallback.style.left=Math.max(0,Math.min(innerWidth-110,r.left+m.clientX-x))+'px';
        n.fallback.style.top=Math.max(0,Math.min(innerHeight-45,r.top+m.clientY-y))+'px';
      };
      const done=()=>{handle.removeEventListener('pointermove',move);persistGeometry();};
      handle.addEventListener('pointermove',move);handle.addEventListener('pointerup',done,{once:true});
      handle.addEventListener('pointercancel',done,{once:true});
    });
  }
  function enableEdgeResize(){
    if(!n.fallback)return;
    n.fallback.querySelectorAll('.rn-resize-edge').forEach(handle=>{
      handle.addEventListener('pointerdown',e=>{
        if(n.mode!=='floating'||e.button!==0)return;
        e.preventDefault();e.stopPropagation();
        const edge=handle.dataset.edge;
        const r=n.fallback.getBoundingClientRect();
        const x=e.clientX,y=e.clientY;
        // Fix top/left explicitly so resizing from the north/west does not
        // inadvertently move the opposite side of the notebook.
        Object.assign(n.fallback.style,{left:r.left+'px',top:r.top+'px',right:'auto',bottom:'auto',width:r.width+'px',height:r.height+'px'});
        handle.setPointerCapture(e.pointerId);
        const clamp=(v,lo,hi)=>Math.max(lo,Math.min(hi,v));
        const move=m=>{
          const dx=m.clientX-x,dy=m.clientY-y;
          let left=r.left,top=r.top,width=r.width,height=r.height;
          const minW=Math.min(320,innerWidth),minH=Math.min(260,innerHeight);
          if(edge.includes('w')){
            left=clamp(r.left+dx,0,r.right-minW);width=r.right-left;
          }else if(edge.includes('e'))width=clamp(r.width+dx,minW,innerWidth-r.left);
          if(edge.includes('n')){
            top=clamp(r.top+dy,0,r.bottom-minH);height=r.bottom-top;
          }else if(edge.includes('s'))height=clamp(r.height+dy,minH,innerHeight-r.top);
          Object.assign(n.fallback.style,{left:left+'px',top:top+'px',width:width+'px',height:height+'px'});
        };
        const done=()=>{handle.removeEventListener('pointermove',move);persistGeometry();};
        handle.addEventListener('pointermove',move);
        handle.addEventListener('pointerup',done,{once:true});
        handle.addEventListener('pointercancel',done,{once:true});
      });
    });
  }
  function restoreEditorPanel(){
    const panel=document.querySelector('.editor-panel');
    panel?.classList.remove('rn-notes-docked');
    if(n.previousActiveTree){
      document.querySelectorAll('.tree-item').forEach(el=>el.classList.toggle('active',el===n.previousActiveTree));
    }
    n.previousActiveTree=null;
  }
  function isDocked(){return n.mode==='docked';}
  // Hide only the docked *view*. Keep its DOM, textarea, draft, saved mode,
  // caret and scroll intact while the central editor shows another file.
  function hideDocked(){
    if(!n.fallback || n.mode!=='docked' || n.fallback.hidden)return false;
    restoreEditorPanel();
    n.fallback.hidden=true;
    return true;
  }
  function showDocked(){
    if(!n.fallback || n.mode!=='docked')return false;
    const panel=document.querySelector('.editor-panel');
    if(!panel)return false;
    if(n.fallback.hidden){
      n.previousActiveTree=document.querySelector('.tree-item.active');
      document.querySelectorAll('.tree-item').forEach(el=>el.classList.toggle('active',el.dataset.file==='notes'));
      n.fallback.hidden=false;
    }
    panel.classList.add('rn-notes-docked');
    n.editor?.focus({preventScroll:true});
    return true;
  }
  function dock(){
    if(!n.fallback||n.mode==='docked')return false;
    const panel=document.querySelector('.editor-panel');
    if(!panel)return false;
    const r=n.fallback.getBoundingClientRect();
    n.floatingRect={left:r.left,top:r.top,width:r.width,height:r.height};
    persistGeometry();
    n.previousActiveTree=document.querySelector('.tree-item.active');
    document.querySelectorAll('.tree-item').forEach(el=>el.classList.toggle('active',el.dataset.file==='notes'));
    n.mode='docked';
    n.fallback.hidden=false;
    n.fallback.classList.remove('rn-fallback');
    n.fallback.classList.add('rn-docked');
    n.fallback.removeAttribute('style');
    panel.appendChild(n.fallback);
    panel.classList.add('rn-notes-docked');
    $('rnDockToggle').textContent='Float notes';
    $('rnDockToggle').title='Move Notes.txt back into a floating window';
    n.editor?.focus({preventScroll:true});
    return true;
  }
  function float(){
    if(!n.fallback||n.mode!=='docked')return false;
    restoreEditorPanel();
    n.mode='floating';
    n.fallback.hidden=false;
    n.fallback.classList.remove('rn-docked');
    n.fallback.classList.add('rn-fallback');
    document.body.appendChild(n.fallback);
    const r=n.floatingRect;
    if(r){
      const w=Math.max(Math.min(320,innerWidth),Math.min(r.width,innerWidth));
      const h=Math.max(Math.min(260,innerHeight),Math.min(r.height,innerHeight));
      Object.assign(n.fallback.style,{left:Math.max(0,Math.min(r.left,innerWidth-w))+'px',top:Math.max(0,Math.min(r.top,innerHeight-h))+'px',right:'auto',bottom:'auto',width:w+'px',height:h+'px'});
    }
    $('rnDockToggle').textContent='Dock in editor';
    $('rnDockToggle').title='Move Notes.txt into the center editor';
    persistGeometry();
    n.editor?.focus({preventScroll:true});
    return true;
  }
  function toggleDock(){
    const changed=n.mode==='docked'?float():dock();
    if(changed)rememberMode();
    return changed;
  }
  function replaceNotes(all){
    if(!n.replaceOpen)return;
    const text=n.editor.value;
    const ranges=window.SweetTextSearch.matches(text,$('rnFind').value,'notes','plain');
    if(!ranges.length)return;
    let selected=ranges;
    if(!all){
      const point=n.matches[n.match]??n.editor.selectionStart;
      selected=[ranges.find(span=>span.start===point)||ranges[0]];
    }
    const value=window.SweetTextSearch.decode($('rnReplaceWith').value);
    const apply=()=>{
      if(n.editor.value!==text){status('Notes changed. Review the replacement again.',true);return;}
      const result=window.SweetTextSearch.replaceRanges(text,selected,value);
      window.SweetTextSearch.replaceTextarea(n.editor,result,selected[0].start+value.length);
      // A real input event from execCommand triggers the existing Notes autosave.
      if(n.buffer!==n.editor.value)n.editor.dispatchEvent(new Event('input',{bubbles:true}));
      n.match=-1;refreshMatches(true,false);$('rnFind').focus();
    };
    if(all)window.SweetTextSearch.confirmAll('Review Notes replacement',text,selected,value,apply);
    else apply();
  }
  function search(action){
    if(!n.editor||!n.fallback||n.fallback.hidden)return;
    if(action==='go-line'){find(false);n.goLine?.open();}
    else find(true,action==='replace');
  }
  function searchIsActive(){return !!(n.editor && n.fallback && !n.fallback.hidden && (n.mode==='docked'||n.lastFocused));}
  function bind(){
    n.editor=$('rnEditor');n.status=$('rnSaveStatus');n.gutter=$('rnLineNumbers');n.highlights=$('rnHighlights');n.lineCount=0;
    $('rnClose').addEventListener('click',()=>{void close();});
    $('rnDockToggle').addEventListener('click',toggleDock);
    $('rnZoomOut').addEventListener('click',()=>setZoom(n.zoom-10));
    $('rnZoomIn').addEventListener('click',()=>setZoom(n.zoom+10));
    $('rnZoom').addEventListener('click',()=>setZoom(100));
    $('rnSaveButton').addEventListener('click',()=>{void flush();});
    $('rnFindToggle').addEventListener('click',()=>find(true));
    $('rnReplaceToggle').addEventListener('click',()=>find(true,true));
    $('rnReplaceOne').addEventListener('click',()=>replaceNotes(false));
    $('rnReplaceAll').addEventListener('click',()=>replaceNotes(true));
    $('rnReplaceWith').addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();replaceNotes(false);}else if(e.key==='Escape'){e.preventDefault();e.stopPropagation();find(false);}});
    $('rnFindClose').addEventListener('click',()=>find(false));
    $('rnFind').addEventListener('input',()=>{n.match=-1;refreshMatches(true);});
    $('rnNext').addEventListener('click',()=>updateMatch(true));
    $('rnPrev').addEventListener('click',()=>updateMatch(true,true));
    $('rnFind').addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();updateMatch(true,e.shiftKey);}});
    n.goLine=window.SweetTextSearch?.bindGoToLine({editor:n.editor,bar:$('rnGoLineBar'),input:$('rnGoLineInput'),status:$('rnGoLineStatus'),closeButton:$('rnGoLineClose'),highlight:$('rnGoLineHighlight')});
    n.stopCursorObserver=window.SweetEditorStatus?.observe(n.editor,updateEditorStatus);
    $('rnRoot').addEventListener('focusin',()=>{n.lastFocused=true;});
    document.addEventListener('focusin',e=>{if(e.target?.id==='sourceText')n.lastFocused=false;});
    n.editor.addEventListener('input',()=>{n.buffer=n.editor.value;n.revision++;renderLineNumbers();if(!$('rnFindBar').hidden)refreshMatches(false,false);status('Unsaved changes');schedule();});
    n.editor.addEventListener('scroll',syncLineScroll);
    n.editor.addEventListener('blur',()=>{if(dirty())schedule();});
    // The in-app fallback lives in the main document; stop the main editor's
    // Ctrl+F/Ctrl+S/Ctrl+Z handlers from stealing the notes shortcuts.
    $('rnRoot').addEventListener('keydown',e=>{
      // 066Z: the same shortcuts work in Notes.txt, whether docked or floating.
      // Do not intercept while typing in the Find field or toolbar.
      if(e.target===n.editor && (e.ctrlKey||e.metaKey) && !e.altKey && e.key.toLowerCase()==='m'){
        e.preventDefault();e.stopPropagation();
        window.SweetLineComments.applyToTextarea(n.editor,e.shiftKey);
        return;
      }
      if(e.key==='Tab' && e.target===n.editor){
        e.preventDefault();
        n.editor.setRangeText('\t',n.editor.selectionStart,n.editor.selectionEnd,'end');
        n.editor.dispatchEvent(new Event('input',{bubbles:true}));
        return;
      }
      if(e.ctrlKey||e.metaKey){
        const k=e.key.toLowerCase();
        if(k==='f'){e.preventDefault();e.stopPropagation();find(true);return;}
        if(k==='h'){e.preventDefault();e.stopPropagation();find(true,true);return;}
        if(k==='i'){e.preventDefault();e.stopPropagation();search('go-line');return;}
        if(k==='s'){e.preventDefault();e.stopPropagation();void flush();return;}
        if(k==='g'){e.preventDefault();e.stopPropagation();updateMatch(true,e.shiftKey);return;}
        if(k==='+'||k==='='){e.preventDefault();e.stopPropagation();setZoom(n.zoom+10);return;}
        if(k==='-'){e.preventDefault();e.stopPropagation();setZoom(n.zoom-10);return;}
        if(k==='z'||k==='y'){e.stopPropagation();return;} // Browser native undo in textarea.
      }
      if(e.key==='Escape' && n.goLine?.visible()){e.preventDefault();e.stopPropagation();n.goLine.close('cancel');return;}
      if(e.key==='Escape' && !$('rnFindBar').hidden){e.preventDefault();e.stopPropagation();find(false);}
    });
    enableDrag($('rnDragHandle'));
    enableEdgeResize();
    if(n.fallback && 'ResizeObserver' in window){n.observer=new ResizeObserver(()=>persistGeometry());n.observer.observe(n.fallback);}
    try{setZoom(Number(localStorage.getItem(projectStorageKey('zoom')))||100);}catch(_){setZoom(100);}
    renderLineNumbers();
  }
  function fallbackWindow(){
    const el=document.createElement('section');el.id='researchNotesFloating';
    el.className='research-notes-window rn-fallback';el.setAttribute('aria-label','Floating research notes');
    el.innerHTML=markup();addResizeHandles(el);document.body.appendChild(el);
    n.mode='floating';
    n.fallback=el;n.doc=document;
    try{
      const saved=JSON.parse(localStorage.getItem(projectStorageKey('geometry'))||'null');
      if(saved && Number.isFinite(saved.left) && Number.isFinite(saved.top)){
        el.style.left=Math.max(0,Math.min(innerWidth-130,saved.left))+'px';
        el.style.top=Math.max(0,Math.min(innerHeight-70,saved.top))+'px';
        el.style.width=Math.max(320,Math.min(innerWidth,saved.width))+'px';
        el.style.height=Math.max(260,Math.min(innerHeight,saved.height))+'px';
      }
    }catch(_){/* default geometry */}
    bind();
    status('Opening notes…');
  }
  async function open(project){
    if(!project)return false;
    if(n.openPromise){
      if(n.project===project && n.mode==='docked')showDocked();
      return n.openPromise;
    }
    if(n.project===project && n.fallback){
      if(n.mode==='docked')showDocked();
      else n.fallback.querySelector('textarea')?.focus({preventScroll:true});
      return true;
    }
    // If the operating system closed PiP while an autosave was in flight,
    // keep the unsaved local draft on reopening instead of replacing it with
    // an older disk snapshot. The same SHA/revision will be saved shortly.
    const unsavedDraft=n.project===project && !!n.sha && dirty();
    // Document Picture-in-Picture cannot be restricted to the SweetG2P tab:
    // its window stays above other tabs and even OS dialogs. Always use the
    // in-app floating panel instead. It belongs to this tab and disappears
    // naturally when the user switches away, while retaining autosave.
    n.project=project;
    const mode=preferredMode();
    fallbackWindow();
    if(mode==='docked')dock();
    n.openPromise=(async()=>{
      try{
        if(unsavedDraft){
          n.editor.value=n.buffer;renderLineNumbers();
          status('Unsaved changes');schedule();
          return true;
        }
        const data=await request('GET');
        if(data.project!==project)throw new Error('The active project changed. Reopen Notes.txt.');
        n.sha=data.sha;n.buffer=data.content;n.revision=0;n.savedRevision=0;n.hasError=false;
        n.editor.value=n.buffer;renderLineNumbers();status('Saved');
      }catch(error){status('Cannot open notes: '+error.message,true);notify(error.message);}
      finally{n.openPromise=null;}
      return true;
    })();
    return n.openPromise;
  }
  async function beforeProjectChange(){return flush();}
  function projectChanged(nextProject){
    if(n.project && n.project!==nextProject){
      clearTimeout(n.timer);n.timer=null;
      clearWindow();
      n.project=null;n.sha=null;n.buffer='';n.revision=n.savedRevision=0;
      n.hasError=false;n.openPromise=null;
    }
  }
  // Background tabs may throttle the autosave timer. Commit the latest
  // completed keystrokes immediately when switching away from SweetG2P.
  document.addEventListener('visibilitychange',()=>{
    if(document.hidden && dirty())void flush();
  });
  window.SweetResearchNotes={open,flush,beforeProjectChange,projectChanged,dirty,dock,float,isDocked,hideDocked,search,searchIsActive};
})();
