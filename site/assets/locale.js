/* Shared browser-language detection for the homepage and privacy entry.
   A fixed policy URL is never redirected; only the generic entry uses this. */
(function(){
  "use strict";
  function detect(){
    var ls=(navigator.languages&&navigator.languages.length)?navigator.languages:[navigator.language||''];
    for(var i=0;i<ls.length;i++){var l=String(ls[i]).toLowerCase();
      if(l.indexOf('zh')===0)return /tw|hk|mo|hant/.test(l)?'zh-TW':'zh-CN';
      if(l.indexOf('ja')===0)return 'ja'; if(l.indexOf('ko')===0)return 'ko';
      if(l.indexOf('es')===0)return 'es';
      if(l.indexOf('en')===0)return 'en';}
    return 'en';
  }
  window.TabetaiLocale={detect:detect};
  var script=document.currentScript;
  if(script&&script.hasAttribute("data-privacy-gateway")){
    location.replace("/privacy/"+detect().toLowerCase()+"/");
  }
})();
