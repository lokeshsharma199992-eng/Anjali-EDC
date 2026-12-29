// Dashboard and safety use the same aggregates as the workbook. No external scripts.
const palette = {blue:'#3072b3',teal:'#1e8979',purple:'#896cbb',coral:'#ce6049',gold:'#dfa031',gray:'#9dadbc'};

function studyHeading(title, controls) {
  return '<header class="study-heading"><div><h1>'+title+'</h1><p>Side effects of oral iron in pregnant women with iron deficiency anaemia</p></div><div class="study-actions">'+controls+'</div></header>';
}

function studyMetric(label, value, note, color) {
  return '<article class="card study-metric" style="--accent:'+palette[color]+'"><span>'+esc(label)+'</span><strong>'+esc(value)+'</strong><span>'+esc(note)+'</span></article>';
}

function chartPanel(title, body, note='') {
  return '<section class="card chart-panel"><h2>'+esc(title)+'</h2>'+body+(note?'<p class="chart-note">'+esc(note)+'</p>':'')+'</section>';
}

function journeyChart(rows) {
  const max = Math.max(1,...rows.map(x=>x.count));
  return '<div class="journey">'+rows.map((x,i)=>
    '<div class="journey-step"><div class="journey-column"><span>'+x.count+'</span><div style="height:'+(x.count/max*85)+'%;background:'+(i<2?palette.blue:palette.teal)+'"></div></div><span>'+esc(x.label)+'</span></div>').join('')+'</div>';
}

function ringChart(items, colors, unit) {
  const total = items.reduce((acc,x)=>acc+x.count,0);
  let turn=0;
  const segments = items.map((x,i)=>{
    const from=turn;
    turn+=total?x.count*100/total:0;
    return colors[i]+' '+from+'% '+turn+'%';
  });
  const fill = total?'conic-gradient('+segments.join(',')+')':'var(--line)';
  return '<div class="ring-wrap"><div aria-hidden="true" class="ring" style="background:'+fill+'"><div><strong>'+total+'</strong>'+unit+'</div></div><ul>'+
    items.map((x,i)=>'<li><i style="background:'+colors[i]+'"></i>'+esc(x.label||x.trimester)+' <b>'+x.count+'</b></li>').join('')+'</ul></div>';
}

function horizontalBars(rows, color) {
  const max = Math.max(1,...rows.map(x=>x.count));
  return '<div class="h-bars">'+rows.map(x=>{
    const name=x.label||x.symptom;
    return '<div class="h-row"><span>'+esc(name)+'</span><div><i style="background:'+color+';width:'+(x.count*100/max)+'%"></i><b>'+x.count+'</b></div></div>';
  }).join('')+'</div>';
}

function trendChart(rows) {
  const values=rows.filter(x=>x.mean!==null).map(x=>x.mean);
  if (!values.length) return '<div class="chart-empty">Add a baseline or visit Hb value to see the trend.</div>';
  const low=Math.max(0,Math.floor(Math.min(...values)*2-1)/2);
  const step=Math.max(.5,Math.ceil((Math.max(...values)+.25-low)/4*2)/2);
  const w=Math.max(500,rows.length*94), y=v=>198-((v-low)/step)*40;
  let svg='', previous=null;
  for (let i=0;i<=4;i++){
    const value=low+i*step;
    svg+='<path stroke="var(--line)" d="M42 '+y(value)+'H'+(w-16)+'"/><text x="34" y="'+(y(value)+5)+'" text-anchor="end">'+value+'</text>';
  }
  rows.forEach((r,i)=>{
    const x=69+(w-115)*i/Math.max(1,rows.length-1);
    svg+='<text text-anchor="middle" x="'+x+'" y="224">'+esc(r.label)+'</text><text text-anchor="middle" x="'+x+'" y="242" font-size="11">n = '+r.n+'</text>';
    if (r.mean===null){previous=null;return}
    const py=y(r.mean);
    if (previous) svg+='<line stroke="'+palette.coral+'" stroke-width="4" x1="'+previous.x+'" y1="'+previous.py+'" x2="'+x+'" y2="'+py+'"/>';
    svg+='<circle cx="'+x+'" cy="'+py+'" r="6" fill="'+palette.coral+'"><title>'+esc(r.label)+' · '+r.mean+' g/dL · n = '+r.n+'</title></circle><text text-anchor="middle" x="'+x+'" y="'+(py-13)+'">'+r.mean+'</text>';
    previous={x,py};
  });
  return '<div class="trend"><svg viewBox="0 0 '+w+' 252" role="img" aria-label="'+esc(rows.map(r=>r.label+' '+fmt(r.mean)+' (n = '+r.n+')').join(', '))+'" style="min-width:'+Math.max(280,rows.length*73)+'px">'+svg+'</svg></div>';
}

function heatmap(d) {
  return '<div class="heat-wrap"><table class="heatmap"><thead><tr><th scope="col">Symptom</th>'+d.weeks.map(w=>'<th scope="col">Week '+w+'</th>').join('')+'</tr></thead><tbody>'+
    d.heat.map(row=>'<tr><th scope="row">'+esc(row.label)+'</th>'+row.cells.map(cell=>{
      if (!cell.n) return '<td aria-label="No entries">—</td>';
      const t=Math.min(cell.pct/65,1);
      const fill=[249,231,226].map((n,i)=>Math.round(n+([181,64,42][i]-n)*t)).join(',');
      return '<td style="background:rgb('+fill+');color:'+(t>=.75?'#fff':'#14283a')+'">'+cell.pct+'%<small>'+cell.k+' / '+cell.n+'</small></td>';
    }).join('')+'</tr>').join('')+'</tbody></table></div>';
}

function attentionTable(d) {
  const rows=d.attention.map(a=>{
    const attr=a.action==='Review query'?'data-nav="Data Queries"':'data-open-participant="'+a.id+'"'+(a.action==='View diary'?' data-jump-tab="Symptom Diary"':'');
    return '<tr><td>'+esc(a.study_id)+'</td><td>'+esc(a.issue)+'</td><td><button class="review-link" '+attr+'>'+esc(a.action)+'</button></td></tr>';
  });
  return '<div class="table-scroll attention"><table><thead><tr><th>Participant</th><th>Issue</th><th>Action</th></tr></thead><tbody>'+
    (rows.join('')||'<tr><td colspan="3" class="empty">No open queries, severe diary reports or pending screenings.</td></tr>')+'</tbody></table></div>';
}

async function dashboard() {
  const d=await api('/api/dashboard');
  const actions=(has('export')?'<a class="btn" href="/api/export.xlsx">Export Excel</a>':'')+
    (has('write')?'<button class="btn primary" data-action="new-participant">＋ Add participant</button>':'');
  return studyHeading('Study dashboard',actions)+
    '<div class="study-metrics">'+
    studyMetric('Enrolled',d.enrolled+' / '+d.target,d.enrollment_percent+'% of target','teal')+
    studyMetric('Pending screening',d.pending_screening,'Awaiting eligibility review','gold')+
    studyMetric('Symptom reports',d.symptom_reports,'Diary entries with severity above 0','coral')+
    studyMetric('Assessments recorded',d.assessments,'All assessment types','blue')+'</div>'+
    '<div class="chart-row journey-row">'+
    chartPanel('Participant journey',journeyChart(d.journey),'Completion requires an explicitly final visit.')+
    chartPanel('Participants by trimester',ringChart(d.trimester_distribution,[palette.teal,palette.blue,palette.purple],'enrolled'))+'</div>'+
    '<div class="chart-row">'+
    chartPanel('Mean haemoglobin (g/dL)',trendChart(d.hb_trend),'Baseline and follow-up visits in date order. Gaps indicate missing readings.')+
    chartPanel('Reported side effects (diary entries)',horizontalBars(d.symptom_distribution,palette.blue))+'</div>'+
    chartPanel('Needs attention',attentionTable(d))+
    '<p class="chart-note">Active participants only. Enrollment requires eligibility and obtained consent.</p>';
}

async function safetyPage() {
  const d=await api('/api/dashboard');
  const total=rows=>rows.reduce((acc,x)=>acc+x.count,0);
  const affected=d.participants?Math.round(100*d.affected/d.participants)+'% of '+d.participants+' active participants':'No active participants';
  return studyHeading('Safety analytics','<button class="btn" data-nav="Analytics">Summary statistics</button><button class="btn primary" data-nav="Data Queries">Data queries</button>')+
    '<div class="study-metrics">'+
    studyMetric('Participants with any side effect',d.affected,affected,'coral')+
    studyMetric('Severe reports',d.severity[2].count,'Of '+d.symptom_reports+' diary reports','gold')+
    studyMetric('Drug-related problems',total(d.drps),'Annexure D records','purple')+
    studyMetric('Open queries',d.open_queries,'Awaiting resolution','teal')+'</div>'+
    '<div class="chart-row safety-row">'+
    chartPanel('Side-effect frequency by week',heatmap(d),'Each percentage shows participants reporting the symptom among those who recorded it that week. A dash means no entries.')+
    chartPanel('Naranjo causality',ringChart(d.naranjo,[palette.coral,palette.gold,palette.blue,palette.gray],'assessed'),'Each recorded Naranjo assessment is counted once.')+'</div>'+
    '<div class="chart-row">'+
    chartPanel('Drug-related problem categories',horizontalBars(d.drps,palette.purple))+
    chartPanel('Severity of side-effect reports',horizontalBars(d.severity,palette.gold))+'</div>'+
    '<p class="chart-note">Active participants only. Week 1 starts on the iron initiation date, or the baseline visit or admission date when initiation is missing. These are descriptive time windows.</p>';
}
