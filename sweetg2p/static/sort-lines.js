/* 066AQ: Pure, offline line sorter for the SweetG2P text editors.
 * A record always moves as a whole: Corpus.cps WORD\tGOLD is never split.
 * Empty lines and full-line comments divide independent sorting blocks.
 * No project file or editor is modified by this module.
 */
(function(root, factory){
  const api=factory();
  if(typeof module==='object' && module.exports)module.exports=api;
  if(root)root.SweetSortLines=api;
})(typeof window!=='undefined'?window:null,function(){
  'use strict';
  const collator=new Intl.Collator('en',{sensitivity:'base',numeric:false});
  const isBoundary=line=>!line.trim()||/^\s*#/.test(line);
  const spelling=(line,fileKind)=>{
    const clean=line.replace(/\r$/,'');
    return ['corpus','exceptions'].includes(fileKind)?clean.split('\t',1)[0].trim():clean.trim();
  };
  const reverse=value=>Array.from(value).reverse().join('');
  function lineForOffset(text,offset){
    let count=0;
    for(let i=0;i<offset;i++)if(text[i]==='\n')count++;
    return count;
  }
  function createPlan(text,selectionStart,selectionEnd,fileKind,order){
    if(!['az','za','suffix'].includes(order))throw Error('Unsupported sort order');
    const corpus=fileKind==='corpus';
    const lines=text.split('\n');
    const selected=selectionStart!==selectionEnd;
    if(!selected && !corpus)return {ok:false,reason:'Select at least two lines before sorting this file.'};
    const first=selected?lineForOffset(text,selectionStart):0;
    // A selection ending just after a newline does not include the next line.
    const last=selected?lineForOffset(text,selectionEnd-1):Math.max(0,lines.length-1);
    const from=Math.max(0,Math.min(first,lines.length-1));
    const to=Math.min(lines.length-1,Math.max(from,last));
    const old=lines.slice(from,to+1);
    const result=old.slice();
    let sortedLines=0,groups=0,anchors=0;
    let at=0;
    while(at<old.length){
      if(isBoundary(old[at])){anchors++;at++;continue;}
      const start=at;
      while(at<old.length && !isBoundary(old[at]))at++;
      const entries=old.slice(start,at).map((line,index)=>{
        const key=spelling(line,fileKind);
        return {line,index,key:order==='suffix'?reverse(key):key};
      });
      entries.sort((a,b)=>{
        const c=collator.compare(a.key,b.key);
        return (order==='za'?-c:c)||a.index-b.index;
      });
      entries.forEach((item,index)=>{result[start+index]=item.line;});
      sortedLines+=entries.length;
      groups++;
    }
    if(sortedLines<2)return {ok:false,reason:'Choose a block containing at least two sortable lines.'};
    const oldValue=old.join('\n');
    const value=result.join('\n');
    const start=from?lines.slice(0,from).join('\n').length+1:0;
    const end=start+oldValue.length;
    return {
      ok:true,start,end,value,oldValue,changed:value!==oldValue,
      sortedLines,groups,anchors,selected,from:from+1,to:to+1,
      preview:result.filter(line=>!isBoundary(line)).slice(0,4).map(line=>spelling(line,fileKind))
    };
  }
  return {createPlan,spelling,isBoundary};
});
