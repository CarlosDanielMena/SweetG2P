/* SweetG2P 066AW — status positions for the two native text editors.
 * Read-only: this module never edits content, selections or project files.
 * Textarea selection offsets are UTF-16; display columns count Unicode codepoints.
 */
(() => {
  'use strict';
  function measure(text, start, end, direction='none') {
    text=String(text??'');
    const length=text.length;
    start=Math.max(0,Math.min(length,Number.isFinite(start)?start:0));
    end=Math.max(start,Math.min(length,Number.isFinite(end)?end:start));
    const caret=direction==='backward'?start:end;
    const before=text.slice(0,caret);
    const line=before.split('\n').length;
    const column=Array.from(before.slice(before.lastIndexOf('\n')+1)).length+1;
    let selectedLines=0;
    if(end>start) {
      const selected=text.slice(start,end);
      selectedLines=selected.split('\n').length;
      // A range ending just after a newline does not include characters
      // from the following line. Avoid counting that line twice.
      if(selected.endsWith('\n'))selectedLines--;
      selectedLines=Math.max(1,selectedLines);
    }
    return {line,column,selectedLines};
  }
  function update(editor,position,selection){
    if(!editor||!position||!selection)return;
    const data=measure(editor.value,editor.selectionStart,editor.selectionEnd,editor.selectionDirection);
    position.textContent=`Ln ${data.line}, Col ${data.column}`;
    selection.textContent=`Sel: ${data.selectedLines} ${data.selectedLines===1?'line':'lines'}`;
    return data;
  }
  function observe(editor,callback){
    if(!editor||typeof callback!=='function')return ()=>{};
    const events=['input','keyup','mouseup','click','select','focus','compositionend'];
    events.forEach(type=>editor.addEventListener(type,callback));
    // In Chromium, select/selectionchange can occur during a drag, not only
    // after mouseup. This makes the count update live while selecting.
    const onSelection=()=>{if(document.activeElement===editor)callback();};
    document.addEventListener('selectionchange',onSelection);
    callback();
    return ()=>{
      events.forEach(type=>editor.removeEventListener(type,callback));
      document.removeEventListener('selectionchange',onSelection);
    };
  }
  window.SweetEditorStatus={measure,update,observe};
})();
