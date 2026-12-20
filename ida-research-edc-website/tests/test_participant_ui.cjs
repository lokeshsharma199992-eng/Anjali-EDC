// Lightweight UI-template/submit tests; run with node tests/test_participant_ui.cjs.
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');
const ctx={console,localStorage:{getItem:()=>null},navigator:{},document:{querySelector:()=>null},FormData:class{constructor(form){this.form=form}get(k){return this.form.values[k]??null}forEach(fn){for(const [k,v] of Object.entries(this.form.values))fn(v,k)}}};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync('static/app.js','utf8').replace(/\ninit\(\);\s*$/,'\n'),ctx);
vm.runInContext(`
const testP={id:7,study_id:'IDA-0007',age:25,trimester:'2nd',screening_status:'Pending',consent_status:'Pending',created_at:'2026-12-20',updated_at:'2026-12-20',demographics:{},obstetric:{},clinical:{notes:'original',extra:'keep'},hospital_code:'TEST'};
state.permissions=['read','write','archive_participants'];
const active=participantRows([testP]);
const archived=participantRows([testP],true);
const editForm=newParticipantModal(testP);
const archiveForm=archiveModal(testP);
state.permissions=['read'];
const readonly=participantRows([testP]);
`,ctx);
for(const [expression,expected] of [
 ['active.includes("data-edit-participant")',true],['active.includes("data-remove-participant")',true],
 ['archived.includes("data-restore-participant")',true],['archived.includes("data-open-participant")',false],
 ['readonly.includes("data-edit-participant")',false],['readonly.includes("data-remove-participant")',false],
 ['editForm.includes("Save changes")',true],['editForm.includes("correction_reason")',true],
 ['archiveForm.includes("Confirm removal")',true],['archiveForm.includes("required maxlength")',true]
])assert.equal(vm.runInContext(expression,ctx),expected,expression);
(async()=>{
 await vm.runInContext(`
 state.editingParticipant=testP;state.page='Participants';let submitted;
 api=async(path,opts)=>{submitted={path,...opts};return {ok:true}};
 renderApp=async()=>{};toast=()=>{};
 createParticipant({preventDefault(){},currentTarget:{values:{age:'27',trimester:'3rd',screening_status:'Pending',consent_status:'Pending',hospital_code:'TEST',admission_date:'',weight_kg:'',height_cm:'',bmi:'',gravida:'',para:'',abortions:'',gestational_weeks:'',baseline_hb:'',baseline_ferritin:'',baseline_tibc:'',consent_type:'Not recorded',consent_date:'',consent_version:'',oral_iron:'',dose_frequency:'',initiation_date:'',concomitant_medications:'',medical_history:'',notes:'corrected',correction_reason:'test correction'}}})
 `,ctx);
 assert.equal(vm.runInContext('submitted.path',ctx),'/api/participants/7');
 assert.equal(vm.runInContext('submitted.method',ctx),'PATCH');
 assert.equal(vm.runInContext('submitted.body.clinical.extra',ctx),'keep');
 assert.equal(vm.runInContext('submitted.body.age',ctx),27);
 assert.equal(vm.runInContext('submitted.body.correction_reason',ctx),'test correction');
 console.log('Participant UI template and edit submission tests passed.');
})().catch(e=>{console.error(e);process.exit(1)});
