// Immediate feedback is local to the form. The API validates every write again.
function showEntryError(form,message) {
  const box=form.querySelector('.submission-error');
  if (!box) return toast(message);
  box.textContent='Data query · '+message;
  box.hidden=false;
  box.scrollIntoView({block:'nearest'});
}

function bindEntryChecks(form) {
  form.insertAdjacentHTML('afterbegin','<div class="submission-error" role="alert" hidden></div>');
  const field=name=>form.elements.namedItem(name);
  for (const el of form.querySelectorAll('input[type=date]')) el.max=today();
  const ranges = {age:[18,120],weight_kg:[1,300],height_cm:[50,250],bmi:[10,100],
    gravida:[1],para:[0],abortions:[0],baseline_hb:[0,30],hb:[0,30]};
  for (const [name,[min,max]] of Object.entries(ranges)) {
    const el=field(name);
    if (!el) continue;
    el.min=min;
    if (max!=null) el.max=max;
  }
  const value=name=>field(name)?.value||'';
  const controls=[...form.querySelectorAll('input[type=number], input[type=date], input[name=study_id], select[name=consent_status], select[name=screening_status]')];
  function review(el,markEmpty=false) {
    const name=el.name;
    const parent=el.closest('.field');
    if (!parent) return;
    let hint=parent.querySelector('.field-query');
    if (!hint) {
      hint=document.createElement('div');
      hint.className='field-query';
      hint.id='query-'+name;
      hint.setAttribute('aria-live','polite');
      parent.append(hint);
      el.setAttribute('aria-describedby',hint.id);
    }
    el.setCustomValidity('');
    let error='', warning='';
    const raw=el.value.trim();
    if (name==='study_id'&&raw) {
      const num=Number(raw.split('-').pop());
      if (!/^(IDA-)?[0-9]{1,8}$/i.test(raw)||!num) error='Enter a number from 1 to 99999999, e.g. IDA-0025.';
    }
    if (name==='medication_start_date' && raw && value('visit_date') && raw>value('visit_date')) error='Start date is after the visit.';
    if (name==='consent_status'&&value('screening_status')==='Eligible'&&raw!=='Obtained') error='Eligibility requires verified consent.';
    if (name==='consent_date'&&!raw&&value('consent_status')==='Obtained') warning='Missing consent date. Saving will flag this for review.';
    if (name==='gravida' && Number(raw)>0) {
      const sum=Number(value('para'))+Number(value('abortions'));
      if (sum>Number(raw)) error='Para plus abortions exceeds gravida.';
      else if (sum===Number(raw)) warning='Verify the counts for this pregnancy. Saving will flag this for review.';
    }
    if (name==='bmi' && raw && Number(value('weight_kg'))>0 && Number(value('height_cm'))>0) {
      const bmi=Number(value('weight_kg'))/Math.pow(Number(value('height_cm'))/100,2);
      if (Math.abs(Number(raw)-bmi)>0.15) warning='Calculated BMI is '+bmi.toFixed(1)+'. Saving will flag this for review.';
    }
    if (el.type==='date'&&el.validity.rangeOverflow) error='Date cannot be in the future.';
    if (error) el.setCustomValidity(error);
    if (!el.validity.valid && (markEmpty || !el.validity.valueMissing)) error=el.validationMessage;
    hint.textContent=error||warning?'Query · '+(error||warning):'';
    hint.hidden=!hint.textContent;
    el.setAttribute('aria-invalid',error?'true':'false');
    hint.classList.toggle('soft',!error);
  }
  form.addEventListener('input',()=>{
    form.querySelector('.submission-error').hidden=true;
    // Auto-BMI runs on the input itself, before this bubbling listener.
    controls.forEach(el=>review(el));
  });
  form.addEventListener('invalid',event=>{
    if (controls.includes(event.target)) review(event.target,true);
  },true);
  queueMicrotask(()=>controls.forEach(el=>review(el)));
}
