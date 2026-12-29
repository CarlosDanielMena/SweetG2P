/* 066BH — Shared, dependency-free editor search and Go to Line primitives.
 * Never writes to GOLD/Rulipop/Notes directly; callers manage undo and saving.
 */
(() => {
  'use strict';
  const decode = value => String(value || '').replace(/\\([nt])/g, (_, kind) => kind === 'n' ? '\n' : '\t');
  const encode = value => String(value || '').replace(/\t/g, '\\t').replace(/\n/g, '\\n');
  const escapeRegex = value => value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const filesWithPhonemes = new Set(['corpus', 'exceptions', 'rules', 'phonemes']);
  const supportsPhonemes = kind => filesWithPhonemes.has(kind);

  function phonemeTokenPositions(text, kind, needle) {
    if (!supportsPhonemes(kind) || !needle || /\s/.test(needle)) return [];
    const result=[];
    let offset=0;
    const lines=text.split('\n');
    for(const line of lines){
      const bare=line.replace(/\r$/, '');
      const trimmed=bare.trim();
      if(!trimmed || trimmed.startsWith('#')){offset+=line.length+1;continue;}
      let spanStart=-1,spanEnd=-1;
      if(kind==='rules'){
        const comment=bare.indexOf('#');
        const instruction=comment>=0?bare.slice(0,comment):bare;
        const arrow=instruction.indexOf('->');
        if(arrow>=0 && instruction.slice(0,arrow).trim()){
          spanStart=arrow+2;
          const slash=instruction.indexOf('/',spanStart);
          spanEnd=slash>=0?slash:instruction.length;
        }
      }else if(kind==='corpus' || kind==='exceptions'){
        const tab=bare.indexOf('\t');
        if(tab>=0 && bare.slice(0,tab).trim()){
          spanStart=tab+1;spanEnd=bare.length;
        }
      }else if(kind==='phonemes'){
        // A .phn entry is one phoneme per (non-comment) line.
        if(trimmed.indexOf(' ')<0 && trimmed.indexOf('\t')<0){
          spanStart=0;spanEnd=bare.length;
        }
      }
      if(spanStart>=0 && spanEnd>spanStart){
        const body=bare.slice(spanStart,spanEnd);
        const tokens=/\S+/gu;
        let m;
        while((m=tokens.exec(body))!==null){
          if(m[0]===needle)result.push({start:offset+spanStart+m.index,end:offset+spanStart+m.index+m[0].length});
        }
      }
      offset+=line.length+1;
    }
    return result;
  }
  function plainPositions(text, needle){
    if(!needle)return [];
    const results=[];
    const regex=new RegExp(escapeRegex(needle),'giu');
    let m;
    while((m=regex.exec(text))!==null){
      results.push({start:m.index,end:m.index+m[0].length});
      if(!m[0].length)regex.lastIndex++;
    }
    return results;
  }
  function matches(text, query, kind='text', mode='plain'){
    const needle=decode(query);
    return mode==='phonemes'?phonemeTokenPositions(text,kind,needle):plainPositions(text,needle);
  }
  function replaceRanges(text,ranges,replacement){
    let output=text;
    for(let i=ranges.length-1;i>=0;i--){const {start,end}=ranges[i];output=output.slice(0,start)+replacement+output.slice(end);}
    return output;
  }
  function previewChanges(text,ranges,replacement,limit=4){
    return ranges.slice(0,limit).map(({start,end})=>{
      const lineStart=text.lastIndexOf('\n',start-1)+1;
      const lineEnd=text.indexOf('\n',end);
      const before=text.slice(lineStart,lineEnd<0?undefined:lineEnd);
      const newLine=before.slice(0,start-lineStart)+replacement+before.slice(end-lineStart);
      return {before,newLine};
    });
  }
  function replaceTextarea(editor,text,caret){
    const beforeTop=editor.scrollTop,beforeLeft=editor.scrollLeft;
    editor.focus({preventScroll:true});editor.setSelectionRange(0,editor.value.length);
    // Chromium's native insertText records the entire replacement as ONE undo
    // step (including Notes.txt, which uses native textarea undo).
    const native=typeof document.execCommand==='function' && document.execCommand('insertText',false,text);
    if(!native){editor.value=text;editor.dispatchEvent(new Event('input',{bubbles:true}));}
    editor.setSelectionRange(Math.min(caret,text.length),Math.min(caret,text.length));
    editor.scrollTop=beforeTop;editor.scrollLeft=beforeLeft;
    return native;
  }
  function confirmAll(title,text,ranges,replacement,callback){
    if(!ranges.length)return;
    const modal=document.createElement('dialog');modal.className='search-replace-confirm';
    const heading=document.createElement('h3');heading.textContent=title;
    const intro=document.createElement('p');intro.textContent=`Replace ${ranges.length} occurrence${ranges.length===1?'':'s'} in the open file?`;
    const list=document.createElement('div');list.className='search-confirm-examples';
    for(const {before,newLine} of previewChanges(text,ranges,replacement)){
      const pair=document.createElement('div');pair.className='search-confirm-pair';
      const old=document.createElement('code');old.textContent='Before: '+before;
      const newer=document.createElement('code');newer.textContent='After:  '+newLine;
      pair.append(old,newer);list.appendChild(pair);
    }
    const controls=document.createElement('div');controls.className='search-confirm-actions';
    const cancel=document.createElement('button');cancel.type='button';cancel.textContent='Cancel';
    const apply=document.createElement('button');apply.type='button';apply.textContent=`Replace All (${ranges.length})`;apply.className='search-confirm-apply';
    controls.append(cancel,apply);modal.append(heading,intro,list,controls);document.body.appendChild(modal);
    const close=()=>{if(modal.open)modal.close();modal.remove();};
    cancel.addEventListener('click',close);
    apply.addEventListener('click',()=>{close();callback();});
    modal.addEventListener('cancel',()=>{modal.remove();});
    modal.showModal();cancel.focus();
  }
  function lineOffset(text,number){
    let from=0;
    for(let i=1;i<number;i++){const next=text.indexOf('\n',from);if(next<0)return -1;from=next+1;}
    return from;
  }
  function bindGoToLine({editor,bar,input,status,closeButton,highlight}){
    let original=null;
    const visible=()=>!bar.hidden;
    function movePreview(){
      if(!original)return;
      const count=editor.value.split('\n').length;
      const line=Number(input.value),valid=/^[1-9]\d*$/.test(input.value)&&line<=count;
      status.textContent=valid?`of ${count}`:`Enter 1–${count}`;
      status.classList.toggle('invalid',!!input.value&&!valid);
      if(!valid)return;
      const style=getComputedStyle(editor),height=parseFloat(style.lineHeight)||21;
      const target=(parseFloat(style.paddingTop)||0)+(line-1)*height;
      editor.scrollTop=Math.max(0,target-Math.max(height,editor.clientHeight/3));
      if(highlight)highlight.style.top=((parseFloat(style.paddingTop)||0)+(line-1)*height-editor.scrollTop)+'px';
      if(highlight)highlight.hidden=false;
    }
    function close(mode='cancel'){
      if(!visible())return;
      const saved=original;original=null;bar.hidden=true;
      if(highlight)highlight.hidden=true;
      if(mode==='cancel'&&saved){
        editor.focus({preventScroll:true});editor.setSelectionRange(saved.start,saved.end,saved.direction);
        editor.scrollTop=saved.top;editor.scrollLeft=saved.left;
      }else if(mode==='accept'){
        const count=editor.value.split('\n').length;
        const line=Number(input.value);
        if(Number.isInteger(line)&&line>=1&&line<=count){
          const offset=lineOffset(editor.value,line);
          editor.focus({preventScroll:true});editor.setSelectionRange(offset,offset);
        }
      }
      // 'mouse' leaves the native click's cursor/selection untouched.
    }
    function open(){
      if(visible())return input.focus();
      original={start:editor.selectionStart,end:editor.selectionEnd,direction:editor.selectionDirection,top:editor.scrollTop,left:editor.scrollLeft};
      const current=editor.value.slice(0,original.start).split('\n').length;
      bar.hidden=false;input.value=String(current);input.focus();input.select();movePreview();
    }
    input.addEventListener('input',movePreview);
    input.addEventListener('keydown',event=>{
      if(event.key==='Escape'){event.preventDefault();event.stopPropagation();close('cancel');}
      else if(event.key==='Enter'){
        event.preventDefault();event.stopPropagation();
        if(/^[1-9]\d*$/.test(input.value)&&Number(input.value)<=editor.value.split('\n').length)close('accept');
      }
    });
    closeButton.addEventListener('click',()=>close('cancel'));
    editor.addEventListener('pointerdown',()=>{if(visible())close('mouse');});
    return {open,close,visible};
  }
  window.SweetTextSearch={decode,encode,matches,supportsPhonemes,replaceRanges,replaceTextarea,confirmAll,bindGoToLine};
})();
