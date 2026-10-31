// Focused result UI checks; no browser, network or installed-instance writes.
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
class Element {
 constructor(tag){this.tag=tag;this.children=[];this.classList={add(){}};}
 append(...items){this.children.push(...items);}
 replaceChildren(...items){this.children=[...items];}
 setAttribute(key,value){this[key]=value;}
}
function el(tag,text=''){const node=new Element(tag);node.textContent=text;return node;}
function text(node){return [node.textContent||'',...(node.children||[]).map(text)].join('\n');}
const context={el,button:(label,fn)=>Object.assign(el('button',label),{onclick:fn}),renderStatePlan(){}};
vm.createContext(context);
const source=fs.readFileSync(path.join(__dirname,'../web/current-restore.js'),'utf8').replace(/^import .*;\r?\n/gm,'').replaceAll('export ','');
vm.runInContext(source,context);
const verified={status:'no_changes',environment_rescanned:true,blockers:[],diff:{change_count:0,unverified_count:0,blocked_resources:0},git_results:[{status:'verified',path:'fixture/ComfyUI',branch_ref:'refs/heads/master',commit:'1234567'}]};
const task={id:'fixture',status:'completed',outcome:'applied',target_label:'Historical',verification:verified,action_results:[]};
assert.equal(context.verifiedRestore(task),true);
for(const verification of [
 {...verified,environment_rescanned:false},
 {...verified,status:'actions_applied'},
 {...verified,diff:{...verified.diff,change_count:1}},
 {...verified,diff:{...verified.diff,unverified_count:1}},
 {...verified,blockers:[{reason:'unknown'}]},
 {...verified,git_results:[{status:'failed'}]},
])assert.equal(context.verifiedRestore({...task,verification}),false);
for(const status of ['partial','failed_rollback','failed_rolled_back'])assert.equal(context.verifiedRestore({...task,status}),false);
const host=new Element('host');context.renderRestoreResult(host,task,(a,b)=>a);
assert.ok(text(host).includes('master'));assert.ok(text(host).includes('1234567'));assert.ok(text(host).includes('恢复验证通过'));
context.renderRestoreResult(host,{...task,status:'partial'},(a,b)=>a);
assert.ok(text(host).includes('不报告成功'));
console.log('Git restore result UI: success gates and branch display passed');
