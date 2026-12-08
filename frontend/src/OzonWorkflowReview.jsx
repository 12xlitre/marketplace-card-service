import {useCallback, useEffect, useMemo, useRef, useState} from 'react';
import WorkflowContentFields, {WorkflowTextDiff} from './WorkflowContentFields';
import {cardDescriptionText} from './cardDescription';
import {contentTextDiff} from './workflowContentReview';
import {canRetryWorkflowDescription, workflowGenerationErrors} from './workflowGenerationErrors';
import {ozonWorkflowReviewStatus, workflowCalendarTaskHref} from './workflowPresentation';
import './OzonWorkflowReview.css';

const sectionLabels = {title:'Заголовок',description:'Описание',characteristics:'Характеристики'};
const waitingStates = {
  planned:'Работа по этой карточке пока не запускалась.',
  queued:'Черновик для этой карточки в очереди.',
  running:'Черновик для этой карточки готовится.',
};
const errorText = {
  ...workflowGenerationErrors,
  workflow_schedule_required:'Чтобы сохранить проверку, назначьте время задачи в календаре.',
  workflow_version_conflict:'Версия задачи изменилась. Обновите данные карточки.',
  workflow_content_review_conflict:'Это поле уже изменили. Обновите данные карточки, чтобы сверить версии.',
  workflow_task_closed:'Задача закрыта.',
  workflow_rate_limited:'Слишком много действий. Подождите минуту и повторите.',
  workflow_card_not_ready:'Данные карточки изменились. Обновите её перед повтором.',
  workflow_ozon_description_too_long:'Описание должно быть не длиннее 6000 символов.',
  workflow_ozon_characteristic_too_long:'Значение характеристики должно быть не длиннее 500 символов.',
  forbidden:'У вас нет прав на сохранение этой задачи.',
};
const staleReviewErrors = new Set(['workflow_version_conflict','workflow_content_review_conflict','workflow_card_not_ready']);
const titleTemplateFields = [
  {key:'type', label:'Тип товара', required:true},
  {key:'brand', label:'Бренд', required:true},
  {key:'series', label:'Серия в одежде и обуви'},
  {key:'model', label:'Модель для шаблонизатора'},
];

function OzonTitleVariants({currentTitle, originalTitle, draftTitle, template, disabled, onApply}) {
  const [templateOpen,setTemplateOpen]=useState(false);
  const [values,setValues]=useState(()=>Object.fromEntries((template?.fields||[]).map(field=>[field.key,field.value])));
  const original=originalTitle.trim();
  const taskDraft=draftTitle.trim();
  const distinctDraft=taskDraft&&taskDraft!==original;
  const current=currentTitle.trim();
  const selected=templateOpen?'template':current&&current===original?'original':distinctDraft&&current===taskDraft?'task':'';
  const parts=titleTemplateFields.map(({key})=>(values[key]||'').trim().replace(/\s+/g,' '));
  const preview=parts[0]&&parts[1]?parts.filter(Boolean).join(' '):'';
  const exceedsLimit=preview.length>300;

  function choose(event){
    const choice=event.target.value;
    setTemplateOpen(choice==='template');
    if(choice==='original')onApply(original);
    if(choice==='task')onApply(taskDraft);
  }

  return <section className="ozon-title-variants" aria-label="Варианты заголовка">
    <label className="field-label">Вариант заголовка
      <select className="select" value={selected} onChange={choose} disabled={disabled}>
        <option value="" disabled>Ручной заголовок</option>
        <option value="original" disabled={!original}>Название из карточки{original?` · ${original}`:''}</option>
        {distinctDraft?<option value="task">Черновик задачи · {taskDraft}</option>:null}
        {template?<option value="template">По полям Ozon{preview&&!exceedsLimit?` · ${preview}`:''}</option>:null}
      </select>
    </label>
    {templateOpen&&template?<section className="ozon-title-template" aria-label="Шаблон заголовка Ozon">
      <div className="ozon-title-template-fields">
        {titleTemplateFields.map(({key,label,required})=><label className="field-label" key={key}>{label}
          <input value={values[key]||''} disabled={disabled} maxLength={300} aria-required={required||undefined}
            onKeyDown={event=>{if(event.key==='Enter'&&!event.nativeEvent.isComposing)event.preventDefault();}}
            onChange={event=>setValues(previous=>({...previous,[key]:event.target.value}))}/>
        </label>)}
      </div>
      <div className="ozon-title-template-preview">
        <strong>Предпросмотр в OptiCards</strong>
        <p>{preview||'Заполните тип товара и бренд. Серию и модель можно оставить пустыми.'}</p>
        {exceedsLimit?<p className="form-error" role="alert">Сократите заголовок до 300 символов.</p>:null}
        <p className="status-note">На витрине название формирует Ozon.</p>
      </div>
      <button className="btn" type="button" disabled={disabled||!preview||exceedsLimit||preview===current}
        onClick={()=>onApply(preview)}>Применить к черновику</button>
    </section>:null}
  </section>;
}

function OzonDescriptionRewrite({currentText, apiRequest, context, disabled, onApply, onReload}) {
  const [instruction,setInstruction]=useState('');
  const [pending,setPending]=useState(false);
  const [error,setError]=useState('');
  const [proposal,setProposal]=useState(null);
  const request=useRef(null);
  const diff=useMemo(()=>proposal&&contentTextDiff(currentText,proposal.description),[currentText,proposal]);
  useEffect(()=>()=>request.current?.abort(),[]);

  async function rewrite(){
    if(disabled||request.current||!currentText.trim()||!instruction.trim())return;
    const controller=new AbortController();
    request.current=controller;
    setPending(true);
    setError('');
    try{
      const {description,explanation}=await apiRequest('/api/content-workflow',{
        method:'POST',signal:controller.signal,
        body:JSON.stringify({action:'rewrite_description',...context,currentText,instruction:instruction.trim()}),
      });
      if(controller.signal.aborted)return;
      if(typeof description!=='string'||!description.trim())throw Error('workflow_generation_response_invalid');
      setProposal({description,explanation,sourceText:currentText});
    }catch(failure){
      if(!controller.signal.aborted){
        setError(failure.message);
        if(staleReviewErrors.has(failure.message))setProposal(null);
      }
    }finally{
      if(!controller.signal.aborted){
        request.current=null;
        setPending(false);
      }
    }
  }

  return <section className="ozon-description-rewrite" aria-label="Редактура описания">
    <label className="field-label">Пожелания к редактуре
      <textarea rows={3} maxLength={2000} value={instruction} disabled={disabled}
        placeholder="Например, сократить повторы и уточнить, для какого сезона подходит товар"
        onChange={event=>setInstruction(event.target.value)}/>
    </label>
    <div className="task-batch-actions ozon-review-actions">
      <button className="btn" type="button" disabled={disabled||pending||!currentText.trim()||!instruction.trim()}
        aria-busy={pending||undefined} onClick={rewrite}>
        {pending?'Переписываем описание…':'Переписать описание'}
      </button>
      {staleReviewErrors.has(error)?<button className="btn" type="button" disabled={disabled||pending} onClick={onReload}>
        Обновить данные карточки
      </button>:null}
    </div>
    {error?<p className="form-error" role="alert">{errorText[error]||'Не удалось получить новый вариант. Повторите редактуру.'}</p>:null}
    {proposal?<section className="cw-comparison ozon-description-proposal" aria-label="Новый вариант описания">
      <strong>Новый вариант описания</strong>
      {proposal.sourceText!==currentText?<p className="status-note">Вариант подготовлен по тексту до последних правок.</p>:null}
      <WorkflowTextDiff diff={diff} beforeLabel="Текущий текст" afterLabel="Предложение GPT" />
      {proposal.explanation?<p className="cw-comparison-reason">{proposal.explanation}</p>:null}
      <div className="task-batch-actions ozon-review-actions">
        <button className="btn primary" type="button" disabled={disabled||pending||!diff.changed} onClick={()=>{
          onApply(proposal.description);
          setProposal(null);
          setError('');
        }}>Использовать вариант</button>
        <button className="btn" type="button" disabled={pending} onClick={()=>setProposal(null)}>Закрыть вариант</button>
      </div>
    </section>:null}
  </section>;
}

export default function OzonWorkflowReview({portalId,taskRun,apiRequest,onNavigate,onBack,onDraftSaved,onDirtyChange,onSavingChange}) {
  const {items,currentIndex,workflowBatchId}=taskRun;
  const cardKey=items[currentIndex].cardKey;
  const [comparison,setComparison]=useState(null);
  const [content,setContent]=useState(null);
  const [error,setError]=useState('');
  const [saving,setSaving]=useState(false);
  const [refresh,setRefresh]=useState(0);
  const [reloading,setReloading]=useState(false);
  const [retrying,setRetrying]=useState(false);
  const stopComparison=useRef(null);
  const work=comparison?.work;
  const dirty=content&&JSON.stringify(content)!==JSON.stringify(work?.card.result);
  const fetchComparison=useCallback(signal=>apiRequest('/api/content-workflow/comparison?'+new URLSearchParams({
    portal_id:portalId,batch_id:workflowBatchId,card_key:cardKey,work:'1',
  }),{signal}),[apiRequest,portalId,workflowBatchId,cardKey]);

  useEffect(()=>{
    const request=new AbortController();
    let timer;
    function stop(){request.abort();clearTimeout(timer);}
    function load(){
      fetchComparison(request.signal).then(value=>{
        if(request.signal.aborted)return;
        setComparison(value);
        setContent(value.work.card.result);
        setReloading(false);
        if(!value.work.card.result&&['generating','awaiting_semantic'].includes(value.work.batch.status)){
          timer=setTimeout(load,5000);
        }
      }).catch(failure=>{
        if(!request.signal.aborted){
          setError(failure.message);
          setReloading(false);
        }
      });
    }
    stopComparison.current=stop;
    load();
    return ()=>{stop();stopComparison.current=null;};
  },[fetchComparison,refresh]);
  useEffect(()=>{onDirtyChange?.(Boolean(dirty));},[dirty,onDirtyChange]);
  useEffect(()=>{onSavingChange?.(saving||retrying);},[saving,retrying,onSavingChange]);
  useEffect(()=>()=>{onDirtyChange?.(false);onSavingChange?.(false);},[onDirtyChange,onSavingChange]);
  useEffect(()=>{
    if(!dirty&&!saving)return;
    const warn=event=>{event.preventDefault();event.returnValue='';};
    window.addEventListener('beforeunload',warn);
    return ()=>window.removeEventListener('beforeunload',warn);
  },[dirty,saving]);

  const canLeave=()=>!saving&&!retrying&&(!dirty||window.confirm('Правки этой карточки не сохранены. Продолжить без сохранения?'));
  function reload(){
    if(!canLeave())return;
    setError('');
    setReloading(true);
    setRefresh(value=>value+1);
  }

  async function retryDescription(){
    if(!canLeave()||reloading)return;
    setError('');
    setRetrying(true);
    try{
      await apiRequest('/api/content-workflow',{
        method:'POST',body:JSON.stringify({portalId,action:'retry_failed_description',batchId:workflowBatchId,
          cardKey,generation:work.batch.generation}),
      });
      setReloading(true);
      setRefresh(value=>value+1);
    }catch(failure){
      setError(failure.message);
    }finally{
      setRetrying(false);
    }
  }

  async function save(event){
    event.preventDefault();
    if(!work?.batch.canReview||!content||saving||reloading)return;
    const advance=event.nativeEvent.submitter?.value==='next';
    setSaving(true);
    setError('');
    let result;
    try{
      result=await apiRequest('/api/content-workflow',{
        method:'POST',body:JSON.stringify({portalId,action:'review_card',batchId:workflowBatchId,cardKey,
          generation:work.batch.generation,reviewRevision:work.reviewRevision,content}),
      });
    }catch(failure){
      setError(failure.message);
      setSaving(false);
      return;
    }
    onDraftSaved?.(result.ozonDraft);
    onDirtyChange?.(false);
    if(advance){
      const nextIndex=items.findIndex(item=>item.cardKey===result.nextCardKey);
      if(nextIndex>currentIndex&&onNavigate?.(nextIndex-currentIndex))return;
      setSaving(false);
      onBack?.();
      return;
    }
    setComparison({...comparison,work:{...work,card:{...work.card,state:'reviewed',result:content},
      workflowReview:result.ozonDraft?.draft?.workflowReview||{}}});
    setSaving(false);
    setReloading(true);
    setRefresh(value=>value+1);
  }

  const mark=work?.workflowReview||{};
  const fields=work?.batch.fields||[];
  const statuses=Object.fromEntries(fields.filter(field=>mark[field]).map(field=>{
    const current=mark[field].batchId===workflowBatchId&&work.card.state==='reviewed'
      && JSON.stringify(content?.[field])===JSON.stringify(work.card.result?.[field]);
    return [field,(current?'':'В черновике карточки · ')+ozonWorkflowReviewStatus(mark[field])];
  }));
  const titleOnly=fields.length===1&&fields[0]==='title';
  const nextReady=work?.cards.slice(currentIndex+1).some(card=>(card.state==='generated'&&card.hasResult)
    || (titleOnly&&card.state==='failed'&&!card.hasResult));
  const failed=work?.card.state==='failed'&&work.batch.status!=='planned';
  const manualField=failed&&work.batch.canReview&&fields.length===1&&['title','description'].includes(fields[0])?fields[0]:'';
  const canRetry=manualField==='description'&&['partial','review'].includes(work.batch.status)&&canRetryWorkflowDescription(work.card.error);
  const originalText=manualField?cardDescriptionText(comparison.original?.[manualField]):'';
  const startManualLabel=manualField==='title'?(originalText.trim()?'Редактировать исходный заголовок':'Написать заголовок')
    :(originalText.trim()?'Редактировать исходное описание':'Написать описание');
  const unavailable=failed?(workflowGenerationErrors[work.card.error]||'Черновик подготовить не удалось.'):
    (waitingStates[work?.batch.status==='planned'?'planned':work?.card.state]||'Черновик для этой карточки пока недоступен.');
  const message=error&&(errorText[error]||'Не удалось выполнить действие. Обновите данные и повторите.');
  return <section className="workspace-strip">
    <div className="strip-head">
      <div><h2>Черновик карточки</h2>{work?.card.state==='reviewed'?<p>Проверено</p>:null}</div>
    </div>
    <section className="task-run-strip">
      <div className="task-run-copy"><span>Карточка {currentIndex+1} из {items.length}</span><strong>{taskRun.title}</strong></div>
      <div className="task-run-progress" aria-label={`Карточка ${currentIndex+1} из ${items.length}`}><span style={{width:`${Math.round((currentIndex+1)/items.length*100)}%`}}/></div>
      <div className="task-run-actions">
        <button className="btn" type="button" disabled={saving||retrying||currentIndex===0} onClick={()=>{if(canLeave())onNavigate?.(-1);}}>Предыдущая</button>
        <button className="btn" type="button" disabled={saving||retrying||currentIndex===items.length-1} onClick={()=>{if(canLeave())onNavigate?.(1);}}>Следующая</button>
      </div>
    </section>
    {!work&&!message?<p className="status-note">Загружаем черновик…</p>:null}
    {work&&!content?<div className="cw-review-field">
      <p className="status-note" role="status">{unavailable}</p>
      {manualField?<div className="task-batch-actions ozon-review-actions">
        {canRetry?<button className="btn primary" type="button" disabled={retrying||reloading} onClick={retryDescription}>
          {retrying?'Ставим в очередь…':'Повторить'}
        </button>:null}
        <button className="btn" type="button" disabled={retrying||reloading} onClick={()=>{
          stopComparison.current?.();
          setError('');
          setContent({[manualField]:originalText});
        }}>{startManualLabel}</button>
      </div>:null}
    </div>:null}
    {work&&content?<form onSubmit={save}>
      <WorkflowContentFields editor={{batch:work.batch,card:work.card,content}} loadedComparison={comparison}
        sectionStatus={statuses} readOnly={!work.batch.canReview||saving||reloading} onChange={setContent}
        titleActions={work.batch.canReview&&fields.includes('title')?<OzonTitleVariants
          key={`${cardKey}:${work.batch.generation}:${work.reviewRevision}:${refresh}`} currentTitle={content.title||''}
          originalTitle={comparison.original?.title||''} draftTitle={work.card.result?.title||''} template={comparison.titleTemplate}
          disabled={saving||reloading} onApply={title=>setContent(current=>({...current,title}))}/>:null}
        descriptionActions={work.batch.canReview? <OzonDescriptionRewrite
          key={`${work.batch.generation}:${work.reviewRevision}:${refresh}`} currentText={content.description||''}
          apiRequest={apiRequest} disabled={saving||reloading}
          context={{portalId,batchId:workflowBatchId,cardKey,generation:work.batch.generation,reviewRevision:work.reviewRevision}}
          onApply={description=>setContent(current=>({...current,description}))} onReload={reload}/>:null}/>
      {work.batch.canReview?<>
        {!work.batch.scheduled?<div className="task-batch-actions">
          <p className="status-note">{errorText.workflow_schedule_required}</p>
          <a className="btn" href={workflowCalendarTaskHref(work.batch)}>Открыть календарь задачи</a>
        </div>:null}
        <div className="task-batch-actions">
          {nextReady?<button className="btn primary" type="submit" value="next" disabled={saving||reloading}>Сохранить и следующая</button>:null}
          <button className={nextReady?'btn':'btn primary'} type="submit" disabled={saving||reloading}>Проверено · сохранить</button>
        </div>
      </>:null}
    </form>:null}
    {message?<div className="cw-review-field">
      <p className="form-error" role="alert">{message}</p>
      <button className="btn mini" type="button" disabled={saving||reloading} onClick={reload}>Обновить данные карточки</button>
    </div>:null}
    {work?<div className="cw-inactive-sections" aria-label="Остальные разделы">
      {Object.entries(sectionLabels).filter(([field])=>!fields.includes(field)).map(([field,label])=>
        <div key={field}><strong>{label}</strong><span>{ozonWorkflowReviewStatus(mark[field],work.related[field])}</span></div>)}
    </div>:null}
  </section>;
}
