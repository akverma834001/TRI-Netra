import { useEffect, useRef, useState } from 'react';
import { api } from '../services/api';
import { RetinalImage } from '../components/RetinalImage';
import type { Language } from '../i18n/translations';

type Eye = 'OD' | 'OS';
type Reason = 'QUALITY' | 'UNCERTAINTY' | 'DISAGREEMENT' | 'ANNOTATION_REVIEW';
type Observation = {event_id: string; screening_id: string; eye: Eye; reason: Reason};
type EyeRecord = {eye: Eye; image_id: string; quality: string; quality_score: number; original_path: string; prototype_grade: string | null; prototype_confidence: number | null; model_version: string | null; analysis_status: string};
type Report = {screening_id: string; scope: string; created_at: string; clinical_validation: string; report_note: string; eyes: EyeRecord[]; reviews: {decision: string; override_grade: string | null; reviewed_at: string}[]; referrals: {status: string; priority: string; scheduled_date: string | null}[]; timeline: {screening_id: string; created_at: string; eyes: EyeRecord[]}[]};
type Smoke = {scope: string; split_counts: Record<string, number>; architecture_parameters: number; epochs: number; test_metrics: Record<string, {count: number; accuracy: number; macro_recall: number; ovr_auroc: number; ece_10_bins: number}>};
type Benchmark = {dataset: string; dataset_url: string; dataset_license: string; deployment: string; selected_models: string[]; split_counts: {train:number;validation:number;test:number}; test_metrics: {accuracy:number; macro_f1:number; quadratic_weighted_kappa:number; ovr_auroc:number; balanced_accuracy:number; per_class_recall:number[]; confusion_matrix:number[][]; image_level_accuracy_ci95:number[]; referable_grade_2_plus_research:{sensitivity:number;specificity:number;auroc:number}; abstention_experiment:{coverage:number;accuracy_among_assessed:number}}};
type AccuracyUpgrade = Benchmark & {target_accuracy:number; target_reached:boolean; test_reuse:string; validation_metrics:{accuracy:number;macro_f1:number;quadratic_weighted_kappa:number}; test_metrics:Benchmark['test_metrics'] & {count:number; referable_grade_2_plus_research:Benchmark['test_metrics']['referable_grade_2_plus_research'] & {confusion_matrix:number[][]}}};
type IndependentPlan = {dataset:string;dataset_url:string;status:string;patient_disjoint:boolean;training_performed:boolean;test_accuracy:number|null;total_images:number;total_patients:number;splits:Record<string,{images:number;patients:number;grade_counts:number[]}>};
type Status = {highres_benchmark?: AccuracyUpgrade | null; independent_dataset_plan?: IndependentPlan | null; accuracy_upgrade?: AccuracyUpgrade | null; real_benchmark?: Benchmark | null; operations?: {sample_count:number;server_errors:number;p95_ms:number|null;clinical_drift:string}; version: string; screening_model: {weight_source: string}; research_model: {smoke_test: Smoke | null}; received_synthetic_observations: number};
const KEY = 'trinetra.synthetic.observations.v1';
const CASES = Array.from({length: 10}, (_, i) => 'SCR-DEMO-' + String(i+1).padStart(2, '0'));
const reasons: Reason[] = ['QUALITY', 'UNCERTAINTY', 'DISAGREEMENT', 'ANNOTATION_REVIEW'];
function readQueue(): Observation[] {
  try {
    const values = JSON.parse(localStorage.getItem(KEY) || '[]');
    return Array.isArray(values) ? values.filter(v => v && typeof v.event_id === 'string' && CASES.includes(v.screening_id) && ['OD','OS'].includes(v.eye) && reasons.includes(v.reason)).slice(0, 25) : [];
  } catch { return []; }
}
function saveQueue(values: Observation[]) { localStorage.setItem(KEY, JSON.stringify(values)); }
const percentage = (x: number | null | undefined) => typeof x === 'number' && Number.isFinite(x) ? (x*100).toFixed(1)+'%' : '—';

export function ResearchLab({lang, screeningId, publicDemo}: {lang: Language; screeningId: string; publicDemo: boolean}) {
  const hi = lang === 'hi';
  const tr = (en: string, hindi: string) => hi ? hindi : en;
  const [status, setStatus] = useState<Status | null>(null);
  const [selected, setSelected] = useState(CASES.includes(screeningId) ? screeningId : CASES[0]);
  const [reportId, setReportId] = useState(screeningId || CASES[0]);
  const [eye, setEye] = useState<Eye>('OD');
  const [reason, setReason] = useState<Reason>('ANNOTATION_REVIEW');
  const [report, setReport] = useState<Report | null>(null);
  const [queue, setQueue] = useState<Observation[]>(readQueue);
  const [message, setMessage] = useState('');
  const [curation, setCuration] = useState<{screening_id:string; flagged_at:string; status:string}[]>([]);
  const [curationMessage, setCurationMessage] = useState('');
  const refreshCuration = () => api.getCurationQueue().then(setCuration).catch(()=>setCurationMessage(tr('Curation queue unavailable or research role required.', 'कतार उपलब्ध नहीं है या शोध भूमिका जरूरी है।')));
  useEffect(()=>{if(!publicDemo) void refreshCuration();},[publicDemo]);
  const [reportError, setReportError] = useState('');
  const [reportAttempt, setReportAttempt] = useState(0);
  const [online, setOnline] = useState(navigator.onLine);
  const [busy, setBusy] = useState(false);
  const running = useRef(false);
  const [comparisonEye, setComparisonEye] = useState<Eye>('OD');
  const [leftVisit, setLeftVisit] = useState('');
  const [rightVisit, setRightVisit] = useState('');
  const loadStatus = () => api.getResearchStatus().then(setStatus).catch(() => setStatus(null));
  useEffect(() => { void loadStatus(); }, []);

  async function flush() {
    if (!publicDemo || running.current || !navigator.onLine) return;
    running.current = true; setBusy(true);
    let count = 0;
    try {
      for (const item of readQueue()) {
        const ack = await api.sendResearchObservation(item);
        if (ack?.received !== true || ack.event_id !== item.event_id) throw new Error('Invalid receipt');
        const pending = readQueue().filter(x => x.event_id !== item.event_id);
        saveQueue(pending); setQueue(pending); count++;
      }
      if (count) { setMessage(tr(`${count} ${count===1 ? "observation" : "observations"} acknowledged by backend.`, `${count} रिकॉर्ड सर्वर ने प्राप्त किए।`)); void loadStatus(); }
    } catch {
      setMessage(tr('No confirmed receipt for remaining observations. They stay queued on this device.', 'बाकी रिकॉर्ड के लिए सर्वर की पुष्टि नहीं मिली। वे इस डिवाइस पर सुरक्षित हैं।'));
    } finally { running.current = false; setBusy(false); }
  }
  useEffect(() => {
    const onOnline = () => { setOnline(true); void flush(); };
    const onOffline = () => setOnline(false);
    window.addEventListener('online', onOnline);
    window.addEventListener('offline', onOffline);
    // Re-read durable outbox after another tab changes it.
    const onStorage = (e: StorageEvent) => { if (e.key === KEY) { setQueue(readQueue()); void flush(); } };
    const retry = window.setInterval(()=>{ if (readQueue().length && navigator.onLine && document.visibilityState==='visible') void flush(); }, 30000);
    window.addEventListener('storage', onStorage);
    if (publicDemo) void flush();
    return () => { window.clearInterval(retry); window.removeEventListener('online', onOnline); window.removeEventListener('offline', onOffline); window.removeEventListener('storage', onStorage); };
  }, [publicDemo]);

  function enqueue() {
    try {
      const records = readQueue();
      if (records.length >= 25) { setMessage(tr('Queue full. Sync pending records first.', 'कतार भरी है। पहले रिकॉर्ड सिंक करें।')); return; }
      const next = [...records, {event_id: crypto.randomUUID(), screening_id: selected, eye, reason}];
      saveQueue(next); setQueue(next);
      setMessage(tr('Saved to this device; waiting for a confirmed server receipt.', 'डिवाइस पर सहेजा गया; सर्वर की पुष्टि का इंतज़ार।'));
      void flush();
    } catch { setMessage(tr('Local storage is unavailable. Nothing was queued.', 'स्थानीय स्टोरेज उपलब्ध नहीं है। रिकॉर्ड नहीं जुड़ा।')); }
  }
  useEffect(() => {
    let alive = true;
    setReport(null); setReportError('');
    if (!reportId) return;
    api.getResearchReport(reportId).then((data: Report) => {
      if (!alive) return;
      if (!Array.isArray(data.timeline) || !Array.isArray(data.eyes)) throw new Error('Invalid report');
      setReport(data);
      setLeftVisit(data.timeline[0]?.screening_id || '');
      setRightVisit([...data.timeline].reverse().find(v => v.screening_id !== data.timeline[0]?.screening_id)?.screening_id || '');
    }).catch(() => { if (alive) setReportError(tr('Report unavailable; reconnect and retry.', 'रिपोर्ट उपलब्ध नहीं है। दोबारा कनेक्ट करें।')); });
    return () => { alive = false; };
  }, [reportId, lang, reportAttempt]);

  function exportReport() {
    if (!report) return;
    const url = URL.createObjectURL(new Blob([JSON.stringify(report, null, 2)], {type:'application/json'}));
    const a = document.createElement('a'); a.href = url; a.download = report.screening_id + '-research.json'; a.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  const smoke = status?.research_model.smoke_test;
  const dr = smoke?.test_metrics.dr_grade;
  const benchmark = status?.real_benchmark;
  const bm = benchmark?.test_metrics;
  const upgrade = status?.accuracy_upgrade;
  const um = upgrade?.test_metrics;
  const highres = status?.highres_benchmark;
  const hm = highres?.test_metrics;
  const independentPlan = status?.independent_dataset_plan;
  const eligible = report?.timeline.filter(v => v.eyes.some(e => e.eye === comparisonEye)) || [];
  const comparison = [leftVisit,rightVisit].map(id => eligible.find(v => v.screening_id === id));
  return <div className="research-lab">
    <div className="research-no-print" style={{marginBottom:20}}>
      <h2 style={{fontSize:28, marginBottom:4}}>{tr('Research & Model Lab', 'अनुसंधान और मॉडल लैब')}</h2>
      <p>{tr('TRI-Netra 3.2 · Local training, model provenance, longitudinal research and confirmed synthetic sync.', 'TRI-Netra 3.2 · स्थानीय ट्रेनिंग, मॉडल जानकारी, पुराने स्कैन और सिंक।')}</p>
      <div className="card" style={{borderLeft:'4px solid var(--brand-amber)', marginBottom:16}}><strong>{tr('Research prototype only — clinical validation not performed.', 'केवल शोध प्रोटोटाइप — क्लिनिकल सत्यापन नहीं हुआ।')}</strong><p>{tr('No new disease detector is active in screening. The small research model is separate from the existing three-eye workflow.', 'स्क्रीनिंग में नया बीमारी मॉडल सक्रिय नहीं है। शोध मॉडल मौजूदा तीन-आई प्रक्रिया से अलग है।')}</p></div>
      <div className="grid-2" style={{marginBottom:16}}>
        <section className="card">
          <h3>{tr('Model registry', 'मॉडल रजिस्ट्री')}</h3>
          <p><strong>TrinetraNet</strong> · {status?.screening_model.weight_source || tr('Status unavailable', 'स्थिति उपलब्ध नहीं')}</p>
          <p><strong>CompactRetinaNet</strong> · {tr('Local-only CPU research model', 'स्थानीय CPU शोध मॉडल')}</p>
          <table style={{width:'100%'}}><thead><tr><th>{tr('Research task', 'शोध कार्य')}</th><th>{tr('Screening readiness', 'स्क्रीनिंग की स्थिति')}</th></tr></thead><tbody>
            {['Diabetic retinopathy','Glaucoma','Macular degeneration','Hypertensive retinopathy'].map((name,i)=><tr key={name}><td>{name}</td><td>{i===0 && benchmark ? tr('Real benchmark; not clinical', 'वास्तविक बेंचमार्क; क्लिनिकल नहीं') : i===0 && smoke ? tr('Synthetic smoke test only', 'केवल सिंथेटिक टेस्ट') : tr('Labels required', 'लेबल आवश्यक')}</td></tr>)}
          </tbody></table>
          <p>{tr('Authorized labelled data and an independent evaluation are required before promoting any model.', 'किसी भी मॉडल को आगे बढ़ाने से पहले अधिकृत लेबल और स्वतंत्र मूल्यांकन आवश्यक है।')}</p>
          <a className="btn btn-secondary btn-sm" href="https://github.com/akverma834001/TRI-Netra/blob/main/RESEARCH-V3.md" target="_blank" rel="noreferrer">{tr('Training guide', 'ट्रेनिंग गाइड')}</a>
        </section>
        <section className="card">
          <h3>{tr('Engineering experiment', 'इंजीनियरिंग प्रयोग')}</h3>
          {smoke && dr ? <><span className="badge badge-amber">{tr('Synthetic only', 'केवल सिंथेटिक')}</span>
            <p>{smoke.split_counts.train} train / {smoke.split_counts.calibration} calibration / {smoke.split_counts.test} test · {smoke.epochs} epochs</p>
            <div className="grid-2" style={{gap:8}}>
              <div><small>{tr('Exact match', 'सटीक मिलान')}</small><h2>{percentage(dr.accuracy)}</h2></div>
              <div><small>{tr('Macro AUROC', 'मैक्रो AUROC')}</small><h2>{dr.ovr_auroc.toFixed(3)}</h2></div>
              <div><small>{tr('Calibration error', 'कैलिब्रेशन त्रुटि')}</small><h2>{percentage(dr.ece_10_bins)}</h2></div>
              <div><small>{tr('Parameters', 'पैरामीटर')}</small><h2>{smoke.architecture_parameters.toLocaleString()}</h2></div>
            </div><p>{tr('A procedural fixture test proves the training and export path runs, not that the model recognizes disease.', 'यह टेस्ट ट्रेनिंग और एक्सपोर्ट की जाँच करता है, बीमारी पहचान की नहीं।')}</p></> : <p>{tr('No experiment artifact available.', 'प्रयोग का परिणाम उपलब्ध नहीं है।')}</p>}
        </section>
      </div>
      {highres && hm && <section className="card" style={{marginBottom:16}}>
        <h3>{tr('224px retinal research experiment', '224px रेटिना शोध प्रयोग')}</h3>
        <span className="badge badge-amber">{tr('Repeat test cohort · research only', 'वही टेस्ट समूह · केवल शोध')}</span>
        <p>{tr('Higher-resolution, WebP-encoded RetinaMNIST images; same underlying official 400-image test as V3 and V3.1.', 'उच्च रिज़ॉल्यूशन WebP रेटिना इमेज; V3 और V3.1 की वही 400 टेस्ट इमेज।')}</p>
        <div className="grid-2" style={{gap:12}}>
          <div><small>{tr('Exact five-grade accuracy', 'पाँच ग्रेड की सटीकता')}</small><h2>{(100*hm.accuracy).toFixed(2)}%</h2><small>{hm.confusion_matrix.reduce((n,r,i)=>n+r[i],0)}/{hm.count} {tr('correct', 'सही')}</small></div>
          <div><small>{tr('Grade 2+ vs 0–1 (binary only)', 'ग्रेड 2+ बनाम 0–1 (बाइनरी)')}</small><h2>{percentage((hm.referable_grade_2_plus_research.confusion_matrix[0][0]+hm.referable_grade_2_plus_research.confusion_matrix[1][1])/hm.count)}</h2><small>AUROC {hm.referable_grade_2_plus_research.auroc.toFixed(3)}</small></div>
          <div><small>Macro F1</small><h2>{hm.macro_f1.toFixed(3)}</h2><small>Balanced accuracy {percentage(hm.balanced_accuracy)}</small></div>
          <div><small>{tr('Target: exact 5-grade 90%', 'लक्ष्य: पाँच ग्रेड 90%')}</small><h2>{highres.target_reached?tr('Reached','पूरा'):tr('Not reached','अधूरा')}</h2></div>
        </div>
        <h4>{tr('Recall by true grade', 'सही ग्रेड के अनुसार रिकॉल')}</h4>
        <p>{hm.per_class_recall.map((r,i)=>i+': '+percentage(r)).join(' · ')}</p>
        <p><strong>{tr('No independent clinical validation. Screening weights unchanged.', 'स्वतंत्र क्लिनिकल सत्यापन नहीं। स्क्रीनिंग मॉडल वही है।')}</strong></p>
        <a href="https://github.com/akverma834001/TRI-Netra/blob/main/HIGHRES-RESEARCH.md" target="_blank" rel="noreferrer">{tr('Methodology, results and limits', 'विधि, परिणाम और सीमाएँ')}</a>
      </section>}
      {independentPlan && <section className="card" style={{marginBottom:16}}>
        <h3>{tr('Independent dataset preparation', 'स्वतंत्र डेटासेट की तैयारी')}</h3>
        <span className="badge badge-amber">{tr('Metadata verified · images required', 'मेटाडेटा सत्यापित · इमेज आवश्यक')}</span>
        <p>{independentPlan.dataset} · {independentPlan.total_images} {tr('images', 'इमेज')} · {independentPlan.total_patients} {tr('patients', 'मरीज')}.</p>
        <table style={{width:'100%'}}><thead><tr><th>{tr('Split', 'स्प्लिट')}</th><th>{tr('Images', 'इमेज')}</th><th>{tr('Patients', 'मरीज')}</th></tr></thead><tbody>{Object.entries(independentPlan.splits).map(([name,split])=><tr key={name}><td>{name}</td><td>{split.images}</td><td>{split.patients}</td></tr>)}</tbody></table>
        <p>{tr('Patient-disjoint split verified from official metadata. The image archive has not been obtained; no model was trained or evaluated on this dataset. ALFEDIAM grading is a separate benchmark.', 'आधिकारिक मेटाडेटा से मरीज स्तर का स्प्लिट सत्यापित है। इमेज आर्काइव नहीं मिला; इस डेटासेट पर ट्रेनिंग या टेस्ट नहीं हुआ। ALFEDIAM अलग बेंचमार्क है।')}</p>
        <a href={independentPlan.dataset_url} target="_blank" rel="noreferrer">{tr('Licensed dataset', 'लाइसेंस वाला डेटासेट')}</a>
      </section>}
      {upgrade && um && benchmark && <section className="card" style={{marginBottom:16}}>
        <h3>{tr('Accuracy improvement experiment', 'सटीकता सुधार प्रयोग')}</h3>
        <p><strong>{tr('Same 400 official test images · five disease grades', 'वही 400 आधिकारिक टेस्ट इमेज · पाँच रोग ग्रेड')}</strong></p>
        <div className="grid-2" style={{gap:12}}>
          <div><small>{tr('V3 baseline', 'V3 बेसलाइन')}</small><h2>{percentage(benchmark.test_metrics.accuracy)}</h2></div>
          <div><small>{tr('New experimental model', 'नया शोध मॉडल')}</small><h2>{(100*um.accuracy).toFixed(2)}%</h2><small>{((um.accuracy-benchmark.test_metrics.accuracy)*100).toFixed(2)} {tr('percentage-point change', 'प्रतिशत अंक का बदलाव')}</small></div>
          <div><small>{tr('Research accuracy target', 'शोध सटीकता लक्ष्य')}</small><h2>{percentage(upgrade.target_accuracy)}</h2><span className={upgrade.target_reached?'badge badge-green':'badge badge-amber'}>{upgrade.target_reached?tr('Target reached','लक्ष्य पूरा'):tr('Target not reached','लक्ष्य पूरा नहीं')}</span></div>
          <div><small>{tr('Validation accuracy', 'वैलिडेशन सटीकता')}</small><h2>{percentage(upgrade.validation_metrics.accuracy)}</h2><small>Macro F1 {um.macro_f1.toFixed(3)} · QWK {um.quadratic_weighted_kappa.toFixed(3)}</small></div>
        </div>
        <p>{tr('Selected models:', 'चुने मॉडल:')} {upgrade.selected_models.join(' + ')}</p>
        <div style={{overflowX:'auto'}}><table style={{width:'100%',textAlign:'center'}}><thead><tr><th>{tr('True / predicted', 'सही / अनुमानित')}</th>{Array.from({length:5},(_,i)=><th key={i}>{i}</th>)}<th>{tr('Recall', 'रिकॉल')}</th></tr></thead><tbody>{um.confusion_matrix.map((r,i)=><tr key={i}><th>{i}</th>{r.map((v,j)=><td key={j} style={{background:i===j?'var(--brand-purple-light)':undefined,fontWeight:i===j?700:400}}>{v}</td>)}<td>{percentage(um.per_class_recall[i])}</td></tr>)}</tbody></table></div>
        <p>{tr('Separate binary grade 2+ vs 0–1 accuracy:', 'अलग बाइनरी ग्रेड 2+ बनाम 0–1 सटीकता:')} <strong>{percentage((um.referable_grade_2_plus_research.confusion_matrix[0][0]+um.referable_grade_2_plus_research.confusion_matrix[1][1])/um.count)}</strong> · {tr('not five-grade accuracy.', 'पाँच ग्रेड की सटीकता नहीं।')}</p>
        <p>{tr('High-confidence subset:', 'उच्च विश्वास वाला सबसेट:')} {percentage(um.abstention_experiment.accuracy_among_assessed)} {tr('accuracy at only', 'सटीकता केवल')} {percentage(um.abstention_experiment.coverage)} {tr('coverage. Not overall accuracy.', 'कवरेज पर। पूरी सटीकता नहीं।')}</p>
        <p><strong>{tr('Mild and proliferative grade recall decreased compared with V3.','V3 की तुलना में हल्के और प्रोलिफेरेटिव ग्रेड का रिकॉल कम हुआ।')}</strong></p>
        <p>{tr('Grade 2+ vs 0–1 research AUROC:', 'ग्रेड 2+ बनाम 0–1 शोध AUROC:')} {um.referable_grade_2_plus_research.auroc.toFixed(3)} · {tr('Sensitivity', 'सेंसिटिविटी')} {percentage(um.referable_grade_2_plus_research.sensitivity)} · {tr('Specificity', 'स्पेसिफिसिटी')} {percentage(um.referable_grade_2_plus_research.specificity)}.</p>
        <p><strong>{tr('Repeat benchmark only, not an independent clinical evaluation. No checkpoint promoted to screening.', 'यह दोबारा बेंचमार्क है, स्वतंत्र क्लिनिकल मूल्यांकन नहीं। स्क्रीनिंग में चेकपॉइंट सक्रिय नहीं है।')}</strong></p>
        <a href="https://github.com/akverma834001/TRI-Netra/blob/main/ACCURACY-RESEARCH.md" target="_blank" rel="noreferrer">{tr('Experiment methodology and limitations','प्रयोग की विधि और सीमाएँ')}</a>
      </section>}
      {benchmark && bm && <section className="card" style={{marginBottom:16}}>
        <h3>{tr('Real retinal-image benchmark', 'वास्तविक रेटिना इमेज बेंचमार्क')}</h3>
        <span className="badge badge-amber">{tr('Research only · not deployed', 'केवल शोध · स्क्रीनिंग में सक्रिय नहीं')}</span>
        <p><strong>{benchmark.dataset}</strong> · {benchmark.split_counts.train} train / {benchmark.split_counts.validation} validation / {benchmark.split_counts.test} held-out test · {benchmark.dataset_license}</p>
        <div className="grid-2" style={{gap:12}}>
          <div><small>{tr('Five-grade accuracy', 'पाँच ग्रेड की सटीकता')}</small><h2>{percentage(bm.accuracy)}</h2><small>95% image-level CI: {bm.image_level_accuracy_ci95.map(percentage).join(' – ')}</small></div>
          <div><small>{tr('Macro F1', 'मैक्रो F1')}</small><h2>{bm.macro_f1.toFixed(3)}</h2><small>Balanced accuracy: {percentage(bm.balanced_accuracy)}</small></div>
          <div><small>Quadratic weighted kappa</small><h2>{bm.quadratic_weighted_kappa.toFixed(3)}</h2></div>
          <div><small>{tr('Grade 2+ vs 0–1 AUROC', 'ग्रेड 2+ बनाम 0–1 AUROC')}</small><h2>{bm.referable_grade_2_plus_research.auroc.toFixed(3)}</h2><small>Sensitivity {percentage(bm.referable_grade_2_plus_research.sensitivity)} · Specificity {percentage(bm.referable_grade_2_plus_research.specificity)}</small></div>
        </div>
        <h4 style={{marginTop:16}}>{tr('Held-out confusion matrix', 'टेस्ट कन्फ्यूजन मैट्रिक्स')}</h4>
        <div style={{overflowX:'auto'}}><table style={{width:'100%',textAlign:'center'}}><thead><tr><th>{tr('True / predicted', 'सही / अनुमानित')}</th>{Array.from({length:5},(_,i)=><th key={i}>{i}</th>)}<th>{tr('Recall', 'रिकॉल')}</th></tr></thead><tbody>{bm.confusion_matrix.map((row,i)=><tr key={i}><th>{i}</th>{row.map((v,j)=><td key={j} style={{background:i===j?'var(--brand-purple-light)':undefined,fontWeight:i===j?700:400}}>{v}</td>)}<td>{percentage(bm.per_class_recall[i])}</td></tr>)}</tbody></table></div>
        <p>{tr('Abstention experiment:', 'कम विश्वास वाला प्रयोग:')} {percentage(bm.abstention_experiment.accuracy_among_assessed)} {tr('accuracy on only', 'सटीकता केवल')} {percentage(bm.abstention_experiment.coverage)} {tr('of test images. This is not full-test accuracy.', 'टेस्ट इमेज पर। यह पूरी टेस्ट सटीकता नहीं है।')}</p>
        <p>{tr('Independent clinical validation and patient-level split verification are absent. The model is not a glaucoma, AMD or hypertensive retinopathy detector.', 'स्वतंत्र क्लिनिकल सत्यापन और मरीज स्तर पर स्प्लिट जाँच उपलब्ध नहीं है। यह अन्य आँख की बीमारियों का मॉडल नहीं है।')}</p>
        <a href={benchmark.dataset_url} target="_blank" rel="noreferrer">{tr('Dataset and license', 'डेटासेट व लाइसेंस')}</a>
      </section>}
      {status?.operations && <section className="card" style={{marginBottom:16}}>
        <h3>{tr('Live API operations', 'लाइव API निगरानी')}</h3>
        <p>{status.operations.sample_count} {tr('recent requests', 'हाल के अनुरोध')} · {status.operations.server_errors} {tr('server errors', 'सर्वर त्रुटियाँ')} · P95 {status.operations.p95_ms ?? '—'} ms</p>
        <small>{tr('Process-local aggregate; resets on restart. Clinical drift cannot be measured without labelled production outcomes.', 'प्रोसेस का कुल डेटा; रीस्टार्ट पर रीसेट। लेबल वाले क्लिनिकल परिणामों के बिना ड्रिफ्ट नहीं माप सकते।')}</small>
      </section>}
      {publicDemo && <section className="card" style={{marginBottom:16}}>
        <h3>{tr('Rural mode · Research observation outbox', 'ग्रामीण मोड · शोध रिकॉर्ड कतार')}</h3>
        <p>{tr('Queue an enumerated observation on a synthetic case. It stays on this device offline and is removed only after the server acknowledges receipt. This is a real network transfer, separate from the old network simulator. No patient data or images are transferred.', 'सिंथेटिक केस पर रिकॉर्ड बनाएँ। ऑफलाइन यह डिवाइस पर रहेगा और सर्वर की पुष्टि के बाद हटेगा। इसमें मरीज का डेटा या फोटो नहीं भेजा जाता।')}</p>
        <div style={{display:'flex',gap:8,flexWrap:'wrap',alignItems:'center'}}>
          <label>{tr('Case', 'केस')} <select className="form-select" value={selected} onChange={e=>{setSelected(e.target.value);setReportId(e.target.value);}}>{CASES.map(c=><option key={c}>{c}</option>)}</select></label>
          <label>{tr('Eye', 'आँख')} <select className="form-select" value={eye} onChange={e=>setEye(e.target.value as Eye)}><option>OD</option><option>OS</option></select></label>
          <label>{tr('Review reason', 'समीक्षा कारण')} <select className="form-select" value={reason} onChange={e=>setReason(e.target.value as Reason)}>{reasons.map(r=><option key={r}>{r}</option>)}</select></label>
          <button className="btn btn-primary" onClick={enqueue}>{tr('Queue observation', 'रिकॉर्ड जोड़ें')}</button>
          <button className="btn btn-secondary" disabled={busy || !online || queue.length===0} onClick={()=>void flush()}>{tr('Sync now', 'अभी सिंक करें')}</button>
        </div>
        <p role="status">{online ? tr('Browser connected', 'ब्राउज़र कनेक्ट है') : tr('Browser offline', 'ब्राउज़र ऑफलाइन')} · {queue.length} {tr('pending on this device', 'इस डिवाइस पर बाकी')} · {status?.received_synthetic_observations ?? '—'} {tr('backend receipts (shared demo)', 'सर्वर पुष्टि (साझा डेमो)')}</p>
        {message && <p role="status">{message}</p>}
        {queue.length>0 && <ul>{queue.map(v=><li key={v.event_id}>{v.screening_id} · {v.eye} · {v.reason}</li>)}</ul>}
        <p style={{fontSize:12}}>{tr('Receipts may reset on a hosting restart without persistent storage. Observations support manual research curation; no automatic retraining.', 'स्थायी स्टोरेज न होने पर रीस्टार्ट में रिकॉर्ड रीसेट हो सकते हैं। इससे स्वतः ट्रेनिंग नहीं होती।')}</p>
      </section>}
      {!publicDemo && <section className="card" style={{marginBottom:16}}>
        <h3>{tr('Manual active-learning curation', 'मैनुअल एक्टिव लर्निंग समीक्षा')}</h3>
        <p>{tr('Flag a stored screening for governance and expert annotation review. This is not automatic retraining or consent to export data.', 'शोध समीक्षा के लिए स्क्रीनिंग चिह्नित करें। यह स्वतः ट्रेनिंग या डेटा एक्सपोर्ट की अनुमति नहीं है।')}</p>
        <button className="btn btn-primary" disabled={!report} onClick={async()=>{try{await api.flagActiveLearning(reportId,'ANNOTATION_REVIEW');setCurationMessage(tr('Flag recorded for manual governance review.', 'रिकॉर्ड समीक्षा के लिए चिह्नित है।'));void refreshCuration();}catch{setCurationMessage(tr('Unable to flag; specialist or research role required.', 'चिह्नित नहीं कर सके; विशेषज्ञ या शोध भूमिका आवश्यक है।'));}}}>{tr('Flag selected screening', 'चुनी हुई स्क्रीनिंग चिह्नित करें')}</button>
        {curationMessage && <p role="status">{curationMessage}</p>}
        {curation.length>0 && <ul>{curation.map((c,i)=><li key={i}>{c.screening_id} · {c.status} · {new Date(c.flagged_at).toLocaleString()}</li>)}</ul>}
      </section>}
    </div>
    <section className="card research-print">
      <div className="research-no-print" style={{display:'flex', gap:8, flexWrap:'wrap', alignItems:'center'}}>
        <h3>{tr('Screening report & timeline', 'स्क्रीनिंग रिपोर्ट और टाइमलाइन')}</h3>
        <button className="btn btn-secondary btn-sm" onClick={()=>{setReportId(screeningId);}}>{tr('Selected screening', 'चुनी हुई स्क्रीनिंग')}</button>
        {publicDemo && <select aria-label="Report case" className="form-select" style={{width:'auto'}} value={reportId} onChange={e=>setReportId(e.target.value)}>{CASES.map(c=><option key={c}>{c}</option>)}</select>}
        <button className="btn btn-secondary btn-sm" onClick={()=>{setReportAttempt(n=>n+1);void loadStatus();}}>{tr("Refresh", "रिफ्रेश")}</button>
        <button className="btn btn-secondary btn-sm" disabled={!report} onClick={exportReport}>{tr('Export JSON', 'JSON एक्सपोर्ट')}</button>
        <button className="btn btn-secondary btn-sm" disabled={!report} onClick={()=>window.print()}>{tr('Print / Save PDF', 'प्रिंट / PDF सहेजें')}</button>
      </div>
      {reportError && <p role="alert">{reportError}</p>}
      {!report && !reportError && <p>{tr('Loading research report…', 'रिपोर्ट लोड हो रही है…')}</p>}
      {report && <>
        <h3>{report.screening_id} · {report.scope} · {new Date(report.created_at).toLocaleDateString()}</h3>
        <p><strong>{tr('Not a diagnostic report.', 'नैदानिक रिपोर्ट नहीं।')}</strong> {report.report_note}</p>
        <div className="grid-2">{report.eyes.map(im=><div key={im.image_id}><strong>{im.eye}</strong><p>{tr('Quality', 'गुणवत्ता')}: {im.quality} ({im.quality_score}/100)</p><p>{tr('Prototype grade', 'प्रोटोटाइप ग्रेड')}: {im.prototype_grade ?? '—'} · {im.analysis_status}</p><p>{tr('Model version', 'मॉडल संस्करण')}: {im.model_version ?? '—'}</p></div>)}</div>
        <h4>{tr('Review and follow-up records', 'समीक्षा व फॉलो-अप रिकॉर्ड')}</h4>
        {report.reviews.length ? <ul>{report.reviews.map((r,i)=><li key={i}>{r.decision} {r.override_grade ?? ''} · {new Date(r.reviewed_at).toLocaleString()}</li>)}</ul> : <p>{tr('No recorded specialist review.', 'विशेषज्ञ समीक्षा दर्ज नहीं है।')}</p>}
        {report.referrals.length ? <ul>{report.referrals.map((r,i)=><li key={i}>{r.priority} · {r.status} · {r.scheduled_date || tr('No date scheduled', 'तिथि तय नहीं')}</li>)}</ul> : <p>{tr('No referral record.', 'रेफरल दर्ज नहीं है।')}</p>}
        <h4>{tr('Longitudinal same-eye comparison', 'एक ही आँख के पुराने स्कैन की तुलना')}</h4>
        <p>{tr('Only actual visits are shown. Differences are not automatically interpreted as disease progression.', 'केवल वास्तविक दर्ज विजिट दिखाई गई हैं। अंतर को बीमारी बढ़ने का प्रमाण नहीं माना जाता।')}</p>
        <ul>{report.timeline.map(v=><li key={v.screening_id}>{v.screening_id} · {new Date(v.created_at).toLocaleDateString()} · {v.eyes.map(e=>e.eye+': '+(e.prototype_grade ?? '—')).join(' / ')}</li>)}</ul>
        <label className="research-no-print">{tr('Eye for comparison', 'तुलना के लिए आँख')} <select value={comparisonEye} onChange={e=>{setComparisonEye(e.target.value as Eye);setLeftVisit('');setRightVisit('');}}><option>OD</option><option>OS</option></select></label>
        {eligible.length<2 ? <p>{tr('At least two distinct visits of the same eye are needed for a comparison.', 'तुलना के लिए एक ही आँख की कम से कम दो अलग विजिट आवश्यक हैं।')}</p> :
          <div className="grid-2">{comparison.map((v,i)=><div key={i}>
            <select className="form-select research-no-print" aria-label={i===0?'First visit':'Second visit'} value={i===0?leftVisit:rightVisit} onChange={e=>i===0?setLeftVisit(e.target.value):setRightVisit(e.target.value)}><option value="">Select visit</option>{eligible.filter(c=>c.screening_id!==(i===0?rightVisit:leftVisit)).map(c=><option key={c.screening_id} value={c.screening_id}>{c.screening_id}</option>)}</select>
            {v && v.eyes.filter(im=>im.eye===comparisonEye).map(im=><div key={im.image_id}><p>{v.screening_id} · {comparisonEye} · {im.quality}</p><RetinalImage src={api.getImageUrl(im.original_path)} alt="Recorded retinal image" style={{maxWidth:'100%',maxHeight:320,objectFit:'contain'}} /></div>)}
          </div>)}</div>}
      </>}
    </section>
  </div>;
}
