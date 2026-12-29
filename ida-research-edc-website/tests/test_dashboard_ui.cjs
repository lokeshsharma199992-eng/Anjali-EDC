const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const ctx=vm.createContext({
  console, localStorage:{getItem:()=>null}, navigator:{}, document:{querySelector:()=>null},
  queueMicrotask, FormData:class {
    constructor(form){this.values=form.values}
    get(k){return this.values[k]??null}
    forEach(fn){for(const [k,v] of Object.entries(this.values))fn(v,k)}
  }
});
for (const name of ['dashboard','entry-checks','app']) {
  vm.runInContext(fs.readFileSync('static/'+name+'.js','utf8').replace(/\ninit\(\);\s*$/,'\n'),ctx);
}
const run=code=>vm.runInContext(code,ctx);
const group=[{label:'Recorded',count:2}];
const data={
  target:96, participants:7, enrolled:4, enrollment_percent:4.2, pending_screening:1,
  symptom_reports:2, assessments:12, journey:group, trimester_distribution:[{trimester:'2nd',count:4}],
  hb_trend:[{label:'Baseline',mean:10,n:2},{label:'Visit 1',mean:null,n:0},{label:'Visit 2',mean:11,n:1}],
  symptom_distribution:[{symptom:'Nausea',count:2}], severe:1, affected:2, attention:[
    {id:3,study_id:'IDA-0003',issue:'<unsafe>',action:'Review query'}],
  drps:group,naranjo:group, severity:[...group,...group,...group], open_queries:1, weeks:[1,2],
  heat:[{label:'Nausea',cells:[{k:1,n:3,pct:33.3},{k:0,n:0,pct:null}]}]
};
ctx.data=data;
(async()=>{
  run("state.permissions=['read','write','export'];api=async()=>data");
  const dashboard=await run('renderPage()');
  assert.match(dashboard,/4 \/ 96/);
  assert.match(dashboard,/Export Excel/);
  assert.match(dashboard,/&lt;unsafe&gt;/);
  assert.equal((dashboard.match(/<circle/g)||[]).length,2);
  assert.doesNotMatch(dashboard,/<line /); // Never join two readings over missing data.
  const safety=await run("state.page='Safety analytics';renderPage()");
  assert.match(safety,/33.3%/);
  assert.match(safety,/No entries/);
  assert.match(safety,/Open queries/);
  for(const html of [dashboard,safety])assert.doesNotMatch(html,/undefined|NaN|Infinity|adherence|Adherence/);
  assert.match(run('visibleNav()'),/Safety analytics/);
  const edit=run("newParticipantModal({study_id:'IDA-0008'})");
  assert.match(edit,/name="study_id" type="text" value="IDA-0008"/);
  assert.doesNotMatch(edit+run('drpModal()')+run("detailPage.call(null)"),/occupation|education|adherence|MARS-5/i);
  run("state.permissions=['read'];state.page='Dashboard'");
  assert.doesNotMatch(await run("renderPage()"),/Export Excel|Add participant/);
  await run(`
    let submitted;
    state.editingParticipant={id:9,study_id:'IDA-0009',updated_at:'now',clinical:{extra:'keep'}};
    state.page='Participants';
    api=async(path,opts)=>{submitted={path,...opts};return {ok:true}};
    renderApp=async()=>{};toast=()=>{};
    createParticipant({preventDefault(){},currentTarget:{values:{age:'27',study_id:'32',correction_reason:'Recheck'}}})
  `);
  assert.equal(run('submitted.body.study_id'),'32');
  assert.equal(run('submitted.body.expected_updated_at'),'now');
  assert.equal(run('submitted.body.correction_reason'),'Recheck');
  assert.equal(run('submitted.body.clinical.extra'),'keep');
  const input = {name:'study_id',type:'text',value:'0',validity:{valid:true},setAttribute(){},
    setCustomValidity(message){this.validationMessage=message;this.validity.valid=!message},
    closest(){return {querySelector:()=>hint}}};
  const hint={classList:{toggle(){}}};
  const form={elements:{namedItem:name=>name==='study_id'?input:null},insertAdjacentHTML(){},
    querySelectorAll:sel=>sel.includes('study_id')?[input]:[],querySelector:()=>({}),
    addEventListener(name,fn){this[name]=fn}};
  ctx.form=form;
  run('bindEntryChecks(form)');
  form.input();
  assert.match(hint.textContent,/Query/);
  input.value='IDA-0025';form.input();
  assert.equal(hint.hidden,true);
  console.log('Dashboard, safety, entry validation, ID correction and role tests passed.');
})().catch(e=>{console.error(e);process.exitCode=1});
