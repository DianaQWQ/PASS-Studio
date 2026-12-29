const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs');
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true});
 try {
 const page=await browser.newPage();
 await page.setContent(fs.readFileSync('frontend/index.html','utf8').replace(/<script[^>]*>[\s\S]*?<\/script>/g,''));
 await page.addScriptTag({path:'frontend/assistant.js'});
 await page.evaluate(()=>{
   window.saved={chats:['A','B'].map(title=>({title,messages:[{role:'user',content:title}]}))};
   window.pywebview={api:{
     ai_history:async()=>structuredClone(saved),ai_models:async()=>({models:['mock']}),
     ai_module_schemas:async()=>[],ai_save:async data=>{if(window.fail)throw Error();window.saved=data},
     ai_start:async()=>({stage:'分析意图',text:'',trace:[]}),
     ai_poll:async()=>({text:'回复'.repeat(++window.count),done:count>=7,trace:[]})
   }};
   window.count=0;
   window.openAssistant();
 });
 await page.waitForFunction(()=>document.querySelector('#ai-model').value==='mock',null,{timeout:3000});
 const result=await page.evaluate(async()=>{
   const click=sel=>document.querySelector(sel).onclick();
   const remove=()=>click('.delete-chat');
   const titles=()=>saved.chats.map(c=>c.title).join('');
   const checks=[];
   click('#ai-list .sidebar-link');
   window.confirm=()=>false;await remove();checks.push(titles());
   window.confirm=()=>true;window.fail=true;await remove();checks.push(titles());
   window.fail=false;await remove();checks.push(titles(),document.querySelector('#ai-feed').textContent);
   document.querySelector('#ai-input').value='你好';
   const sending=click('#ai-send');
   await new Promise(r=>setTimeout(r,50));
   checks.push(document.querySelector('.ai-progress').textContent.includes('分析意图'));
   await sending;
   checks.push(document.querySelector('.ai-progress').textContent.includes('字符/秒'),titles());
   return checks;
 });
 assert.deepEqual(result,['AB','AB','B','',true,true,'你好B']);
 console.log('Assistant UI passed');
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
