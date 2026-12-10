const fs = require('fs');
const vm = require('vm');
const assert = require('assert/strict');
const nodes = {};
const node = id => nodes[id] ||= {value:'',checked:false,textContent:'',innerHTML:'',hidden:false,
  classList:{toggle(){},contains(){return false;},add(){}},setAttribute(){},getAttribute(){return '';},
  addEventListener(){},insertAdjacentHTML(){},replaceChildren(){},options:[{}]};
for(const id of ['search','country','city','theme','notable','filter-summary'])node(id);
node('time').value='all'; node('rank').value='citations';
const context = vm.createContext({assert,console,URL,URLSearchParams,setTimeout,location:{search:'',pathname:'/atlas.html',hash:''},history:{replaceState(){throw Error('blocked');}},Option:function(){},
  fetch:()=>new Promise(()=>{}), getComputedStyle:()=>({getPropertyValue:()=>''}),
  document:{getElementById:node,body:node('body'),querySelector:()=>null,querySelectorAll:()=>[],createElement:()=>({append(){}}),addEventListener(){}},
  localStorage:{getItem:()=>null,setItem(){}}, nodes});
vm.runInContext(fs.readFileSync('skill/field-atlas/assets/app.js','utf8').split('(async()=>{')[0],context);
vm.runInContext(fs.readFileSync(process.argv[2],'utf8'),context);
