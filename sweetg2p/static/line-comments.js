/* Hotfix 066Z — shared, local-only line comment shortcuts for text editors.
 * Ctrl+M prepends one # per affected line. Ctrl+Shift+M removes only one #.
 * Works with UTF-16 textarea selections, including IPA combining characters.
 * The last line is excluded if the selected text ends at its first column.
 */
(() => {
  'use strict';
  function transform(source, selectionStart, selectionEnd, uncomment=false) {
    const text=String(source);
    const start=Math.max(0,Math.min(text.length,selectionStart));
    const end=Math.max(start,Math.min(text.length,selectionEnd));
    const selected=end>start;
    const from=start===0?0:text.lastIndexOf('\n',start-1)+1;
    // Selection ending just after a newline does not select the next line.
    const inclusiveEnd=selected && text[end-1]==='\n' ? end-1 : end;
    const finalBreak=text.indexOf('\n',inclusiveEnd);
    const to=finalBreak<0?text.length:finalBreak;
    const chunk=text.slice(from,to);
    const rows=chunk.split('\n');
    let pos=from;
    const operations=[];
    const changed=rows.map(line=>{
      if(!uncomment){
        operations.push({position:pos,remove:0,add:1});
        pos+=line.length+1;
        return '#'+line;
      }
      // Remove a single leading #, optionally after indentation, but never
      // an inline # such as a context comment after a Rulipop instruction.
      const match=/^([ \t]*)#/.exec(line);
      if(!match){pos+=line.length+1;return line;}
      operations.push({position:pos+match[1].length,remove:1,add:0});
      pos+=line.length+1;
      return line.slice(0,match[1].length)+line.slice(match[1].length+1);
    }).join('\n');
    if(!operations.length)return null;
    // A collapsed cursor stays on the same original character. When the
    // selection begins at column 0, include the new # within the selection.
    const shift=(offset,isStart)=>{
      let move=0;
      for(const op of operations){
        if(op.add){
          if(op.position<offset || (op.position===offset && (!selected || !isStart)))move++;
        }else{
          if(op.position<offset)move-=Math.min(op.remove,offset-op.position);
        }
      }
      return offset+move;
    };
    return {
      from,to,replacement:changed,
      selectionStart:shift(start,true),
      selectionEnd:shift(end,false),
    };
  }
  function applyToTextarea(editor,uncomment=false) {
    if(!editor || editor.readOnly || editor.disabled)return false;
    const result=transform(editor.value,editor.selectionStart,editor.selectionEnd,uncomment);
    if(!result)return false;
    const scrollTop=editor.scrollTop,scrollLeft=editor.scrollLeft;
    const selectionDirection=editor.selectionDirection||'none';
    // execCommand creates a native undo checkpoint in Chrome/Firefox.
    // Use setRangeText as a fallback (the central editor also keeps a
    // dedicated history). Never use clipboard APIs or modify another field.
    editor.setSelectionRange(result.from,result.to);
    let native=false;
    const doc=editor.ownerDocument;
    if(doc && typeof doc.execCommand==='function'){
      try{native=doc.execCommand('insertText',false,result.replacement);}catch(_){native=false;}
    }
    if(!native){
      editor.setRangeText(result.replacement,result.from,result.to,'end');
      const win=doc?.defaultView;
      if(win?.Event)editor.dispatchEvent(new win.Event('input',{bubbles:true}));
    }
    editor.setSelectionRange(result.selectionStart,result.selectionEnd,selectionDirection);
    editor.scrollTop=scrollTop;editor.scrollLeft=scrollLeft;
    return true;
  }
  window.SweetLineComments={transform,applyToTextarea};
})();
