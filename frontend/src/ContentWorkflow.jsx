import {useCallback,useEffect,useRef,useState} from 'react';
import './contentWorkflow.css';
import {MailComposer} from './ClientMail';
import {DayDialog} from './WorkCalendar';
import {cardSelectionIssues, cardSelectionSummary, matchWorkflowCards, workflowCardKey, workflowCardIdentifiers} from './workflowCardSelection';
import {visibleWorkflowBatches} from './workflowTaskVisibility';
import {canRetryWorkflowDescription,workflowGenerationErrors} from './workflowGenerationErrors';
import {nextWorkflowContentCard, workflowCalendarLabel, workflowCalendarTaskHref, workflowCardRun, workflowContentTaskTitle, workflowDeliveryText, workflowSemanticProgress, workflowTaskTitle} from './workflowPresentation';
import WorkflowContentFields from './WorkflowContentFields';

const endpoint='/api/content-workflow';
const labels={planned:'Не начата',collecting:'Подбор СЯ в фоне',review:'Проверка специалистом',partial:'Есть ошибки',
  awaiting_semantic:'Ожидает согласованного СЯ',generating:'Переоптимизация',account_review:'Передано аккаунту',
  client_review:'На согласовании клиента',approved:'Выполнено',changes_requested:'На доработке',cancelled:'Отменено',
  archived:'Архив плана',sending:'Отправляется',pending:'В очереди',sent:'Отправлено',blocked:'Ожидает настройки',uncertain:'Требует проверки доставки',superseded:'В истории',in_progress:'В работе',queued:'В очереди',empty:'MPStats не нашёл запросов',ready:'Подбор готов',generated:'Проверить контент',reviewed:'Проверено',running:'Готовим',failed:'Ошибка'};
const messages={...workflowGenerationErrors,semantic_source_rate_limited:'MPStats ограничил частоту запросов. Продолжите позже.',semantic_source_access_denied:'MPStats не разрешил получить запросы. Проверьте доступ.',semantic_source_unavailable:'Не удалось получить данные MPStats для этой карточки.',semantic_model_rate_limited:'Модель ограничила частоту запросов. Продолжите позже; проверенные части сохранены.',semantic_model_access_denied:'Нет доступа к подключённой модели. Проверьте подключение.',semantic_model_unavailable:'Модель временно недоступна. Проверенные части сохранены.',crm_deal_required:'Привяжите сделку Б24 в настройках кабинета.',crm_scope_required:'Добавьте вебхуку Б24 право CRM.',workflow_rate_limited:'Слишком много действий. Подождите минуту и повторите.',forbidden:'Нет прав на это действие.',workflow_contacts_required:'Заполните контактное лицо, email и телефон клиента.',
  semantic_model_timeout:'Модель несколько раз не успела ответить. Проверенные запросы сохранены; продолжите позже.',
  semantic_model_refused:'Подключённая модель отказалась проверять запросы. Сохранённый источник MPStats доступен в карточке.',
  semantic_model_request_rejected:'Сервис модели отклонил запрос. Проверенные части сохранены.',
  semantic_source_request_rejected:'MPStats отклонил запрос данных по карточке (HTTP 422).',
  workflow_schedule_required:'Сначала назначьте плановую длительность задачи в календаре.',workflow_cards_required:'Выберите от 1 до 200 карточек.',workflow_assignee_required:'Выберите исполнителя с доступом к кабинету.',
  workflow_approval_proof_required:'Укажите дату и приложите подтверждение клиента (до 2 МБ).',
  workflow_version_conflict:'Версия изменилась. Обновите задачу и проверьте актуальный файл.',
  workflow_plan_approval_required:'Сначала подтвердите план клиентом.',workflow_semantic_required:'Нужно СЯ этого набора.',
  workflow_internal_semantic_incomplete:'В итоговом СЯ одной из карточек нет запросов для контента.',
  semantic_relevance_incomplete:'Модель вернула решения не для всех запросов. Проверенные части сохранены.',semantic_relevance_invalid_response:'Модель вернула некорректный ответ. Проверенные части сохранены.',semantic_final_missing:'Сначала сохраните итоговое СЯ в карточке.',workflow_final_snapshot_required:'Откройте карточку и заново сохраните итоговое СЯ.',
  workflow_card_not_ready:'Карточка ещё не готова к проверке.',workflow_review_all_cards:'Проверьте и подтвердите все карточки набора.',
  workflow_day_overloaded:'На этот день не хватает рабочего времени.',workflow_duration_required:'Выделите от 1 до 480 минут на один день. Большую работу разделите по дням.',
  workflow_time_overlap:'Выбранное время пересекается с другой задачей. Измените длительность или время в общем календаре.',workflow_nonworking_day:'Это нерабочий день специалиста.',workflow_outside_period:'Дата находится за границами периода.',
  workflow_mail_not_configured:'Для отправки администратор должен подключить почту. Файл можно скачать и передать клиенту вручную.',
  workflow_file_scope_mismatch:'Состав или защищённые поля файла изменены. Загрузите файл из этой задачи.',
  workflow_decision_required:'В согласовании укажите «Да» или «Нет».',workflow_formulas_forbidden:'Формулы в файле согласования запрещены.',
  workflow_task_closed:'Задача уже завершена или отменена.',
  semantic_relevance_not_configured:'Не подключена модель для проверки СЯ.',
  workflow_bitrix_mapping_required:'Для исполнителя не указан ID Б24.',workflow_bitrix_not_configured:'Подключите Б24 в настройках уведомлений.',
  workflow_delivery_unknown:'Исход доставки неизвестен. Проверьте отправку перед ручным повтором.',workflow_delivery_failed:'Отправка не выполнена. Проверьте настройки.',
  workflow_smtp_password_required:'Для первого подключения нужен пароль приложения.',workflow_invalid_email:'Проверьте адрес электронной почты.',
  workflow_invalid_smtp:'Укажите SMTP-сервер, порт и защищённый режим подключения.'};
messages.workflow_pdf_text_too_long='Название клиента или контакты менеджера не помещаются в PDF. Сократите их и повторите.';
messages.workflow_pdf_unsupported_character='В данных для PDF есть неподдерживаемый символ. Уберите эмодзи или необычные знаки и повторите.';
messages.workflow_task_not_found='Задача недоступна по этой ссылке.';
messages.workflow_reassign_busy='Дождитесь окончания обработки карточек перед сменой исполнителя.';
messages.workflow_reassign_calendar_conflict='У нового исполнителя конфликт в календаре. Проверьте его рабочие дни и занятость.';
const keyOf=workflowCardKey;
const today=()=>new Intl.DateTimeFormat('sv-SE',{timeZone:'Europe/Moscow'}).format(new Date());
const shift=(day,n)=>{const date=new Date(day+'T12:00:00Z');date.setUTCDate(date.getUTCDate()+n);return date.toISOString().slice(0,10)};
const id=()=>crypto.randomUUID();
function ErrorNote({error}){return error?<p className="form-error" role="alert">{messages[error]||'Не удалось выполнить действие. Обновите данные и повторите.'}</p>:null}
function Status({value,label}){return <span className={'cw-status '+(value==='approved'||value==='reviewed'?'good':'')}>{label||labels[value]||value}</span>}
async function attachment(file,limit=2*1024*1024){
  if(file.size>limit)throw Error('workflow_approval_proof_required');
  const dataUrl=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result);reader.onerror=reject;reader.readAsDataURL(file)});
  return {name:file.name,type:file.type,size:file.size,dataUrl};
}

function useWorkflowPoll(path,apiRequest){
  const [state,setState]=useState(null);
  const refresh=useRef(null);
  const reload=useCallback(async()=>refresh.current?.()||null,[]);
  useEffect(()=>{
    if(!path)return;
    let active=true,timer,request;
    async function load(){
      clearTimeout(timer);
      request?.abort();
      const controller=new AbortController();
      request=controller;
      try{
        const value=await apiRequest(path,{signal:controller.signal});
        if(!active||controller.signal.aborted)return null;
        setState({path,value,error:''});
        return value;
      }catch(failure){
        if(!active||controller.signal.aborted)return null;
        setState(previous=>({path,value:previous?.path===path&&![401,403,404].includes(failure.status)?previous.value:null,error:failure.message}));
        throw failure;
      }finally{
        if(active&&!controller.signal.aborted)timer=setTimeout(poll,5000);
      }
    }
    function poll(){load().catch(()=>{});}
    refresh.current=load;
    poll();
    return ()=>{active=false;clearTimeout(timer);request?.abort();refresh.current=null;};
  },[path,apiRequest]);
  return {
    value:state?.path===path?state.value:null,
    error:state?.path===path?state.error:'',
    reload,
  };
}

export default function ContentWorkflow(props){
  return <PortalContentWorkflow key={props.portal.id} {...props}/>;
}

function PortalContentWorkflow({portal,cards=[],onOpenCard,apiRequest,onExportReport,onNotice,mode='periods'}){
  const [error,setError]=useState(''),[busy,setBusy]=useState(false);
  const [selected,setSelected]=useState(()=>{
    const params=new URLSearchParams(location.search);
    const linkedTask=params.get('portal')===String(portal.id)?params.get('workflow'):'';
    return linkedTask||sessionStorage.getItem('workflow:'+portal.id)||'';
  });
  const [create,setCreate]=useState(null),[approval,setApproval]=useState(null),[editor,setEditor]=useState(null),[mail,setMail]=useState(null),[incoming,setIncoming]=useState(null);
  const [suggestions,setSuggestions]=useState(null),[planning,setPlanning]=useState(null),[assignment,setAssignment]=useState(null);
  const base=endpoint+'?portal_id='+encodeURIComponent(portal.id);
  const {value:data,error:listError,reload:reloadList}=useWorkflowPoll(base,apiRequest);
  const {value:detail,error:detailError,reload:reloadDetail}=useWorkflowPoll(selected?base+'&batch_id='+encodeURIComponent(selected):null,apiRequest);
  const selectedBatch=data?.batches.find(batch=>batch.id===selected);
  const hasSelectedBatch=Boolean(selectedBatch);
  useEffect(()=>{
    if(!hasSelectedBatch)return;
    sessionStorage.setItem('workflow:'+portal.id,selected);
    const url = new URL(location.href);
    url.searchParams.set('portal',portal.id);
    url.searchParams.set('tab',mode==='periods'?'work-periods':'tasks');
    url.searchParams.set('workflow',selected);
    if(url.href!==location.href)window.history.replaceState(window.history.state,'',url);
  },[portal.id,mode,selected,hasSelectedBatch]);
  useEffect(()=>{
    const open=event=>{
      if(String(event.detail.portalId)===String(portal.id)){
        setError('');
        setSelected(event.detail.batchId);
        reloadList().catch(()=>{});
      }
    };
    window.addEventListener('opticards-open-workflow',open);
    return()=>window.removeEventListener('opticards-open-workflow',open);
  },[portal.id,reloadList]);
  const download=file=>{location.assign(endpoint+'/file?portal_id='+encodeURIComponent(portal.id)+'&id='+encodeURIComponent(file))};
  async function reload(){
    const [,next]=await Promise.all([reloadList(),reloadDetail()]);
    return next?.batch||null;
  }
  async function act(action,payload={},afterReload){
    setBusy(true);setError('');
    try{
      const result=await apiRequest(endpoint,{method:'POST',body:JSON.stringify({portalId:portal.id,action,...payload})});
      const batch=await reload();
      afterReload?.(batch);
      return result;
    }
    catch(e){setError(e.message);if(e.message==='workflow_day_overloaded')setSuggestions({...e.payload,batchId:payload.batchId,minutes:payload.minutes,day:payload.day});throw e}
    finally{setBusy(false)}
  }
  const safe=(action,payload)=>act(action,payload).catch(()=>null);
  if(!data)return <section className="workspace-strip"><h2>План, задачи и согласование</h2><p>Загружаем рабочий процесс…</p><ErrorNote error={error||listError}/></section>;
  const plans=data.plans,batches=visibleWorkflowBatches(data.batches,mode),byId=new Map(data.batches.map(b=>[b.id,b]));
  const current=detail?.batch?.id===selected&&selectedBatch?detail.batch:null;
  const shownTask=current||selectedBatch;
  const canWork=current && (data.canManage||current.assignee===data.login) && current.status!=='archived';
  const canReassign=data.canManage&&current&&!['approved','cancelled','archived'].includes(current.status);
  const assignmentPeople=data.people.filter(person=>person.canExecute&&person.login!==assignment?.previousAssignee);
  const semanticProgress=current?.kind==='semantic'?workflowSemanticProgress(current.cards):null;
  const opensContentInCard=portal.marketplace==='Ozon'&&current?.kind==='content';
  const canReviewContent=canWork&&current.kind==='content'&&!['approved','cancelled'].includes(current.status);
  const canEditFailedDescription=opensContentInCard&&canReviewContent&&current.fields.length===1&&current.fields[0]==='description';
  const canRetryFailedDescription=canEditFailedDescription&&['partial','review'].includes(current.status)
    &&!current.cards.some(card=>['queued','running'].includes(card.state));
  const firstContentCard=canReviewContent?nextWorkflowContentCard(current.cards):null;
  const nextContentCard=canReviewContent&&editor?.batch.id===current.id?nextWorkflowContentCard(current.cards,editor.card.cardKey):null;
  const parentSemantic=current?.kind==='content'?byId.get(current.parentId):null;
  const contentTasks=current?.kind==='semantic'?data.batches.filter(b=>b.parentId===current.id&&!['archived','cancelled'].includes(b.status)):[];
  const canStartFromSavedSemantic=canWork&&parentSemantic&&!['approved','archived','cancelled'].includes(parentSemantic.status)
    &&!current.semanticSourceLocked&&!['generating','approved','cancelled'].includes(current.status)
    &&current.cards.some(c=>['queued','failed','empty'].includes(c.state));
  const savedSemanticComplete=parentSemantic?.cards.length>0&&parentSemantic.cards.every(c=>c.hasSemanticFinal);
  function choose(batch){
    if(batch.id===selected)return;
    setError('');
    setSelected(batch.id);
  }
  async function saveAssignment(event){
    event.preventDefault();
    if(busy||!assignment.assignee)return;
    const {batchId,generation,previousAssignee,assignee}=assignment;
    try{
      await act('reassign_task',{batchId,generation,previousAssignee,assignee});
      setAssignment(null);
    }catch(failure){
      setAssignment(draft=>draft?{...draft,conflictDay:failure.payload?.day||''}:null);
    }
  }
  function openContentReview(batch,card){
    if(opensContentInCard){
      openWorkflowCard(card,batch.cards);
    }else{
      setEditor({batch,card,content:structuredClone(card.result)});
    }
  }
  async function saveContentReview(event){
    event.preventDefault();
    if(busy)return;
    const advance=event.nativeEvent.submitter?.value==='next';
    try{
      await act('review_card',{batchId:editor.batch.id,cardKey:editor.card.cardKey,generation:editor.batch.generation,content:editor.content},batch=>{
        const next=advance&&batch?.id===editor.batch.id&&!['approved','cancelled','archived'].includes(batch.status)
          ?nextWorkflowContentCard(batch.cards,editor.card.cardKey):null;
        if(next)openContentReview(batch,next);
        else setEditor(null);
      });
    }catch{}
  }
  const openWorkflowCard=(card,runCards)=>{
    const source=cards.find(c=>keyOf(c)===card.cardKey);
    if(source)onOpenCard?.(source,{sellerTab:mode==='periods'?'work-periods':'tasks',
      backLabel:'Вернуться к задаче',taskRun:current.kind==='semantic'||opensContentInCard?workflowCardRun(current,card.cardKey,runCards):null});
  };
  const renderCard=(card,runCards)=><div className="cw-card" key={card.cardKey}>
    <div>
      <strong>{card.title}</strong>
      <p>{card.cardKey} · <Status value={card.state}/>{card.job?.total?' · '+card.job.completed+'/'+card.job.total+' запросов':''}</p>
      <ErrorNote error={card.error}/>
    </div>
    <div className="task-batch-actions">
      <button className="btn mini" onClick={()=>openWorkflowCard(card,runCards)}>
        {canEditFailedDescription&&card.state==='failed'?'Редактировать описание':'Открыть карточку'}
      </button>
      {canRetryFailedDescription&&card.state==='failed'&&canRetryWorkflowDescription(card.error)?
        <button className="btn mini" disabled={busy} onClick={()=>safe('retry_failed_description',{
          batchId:current.id,cardKey:card.cardKey,generation:current.generation,
        })}>Повторить</button>:null}
      {semanticProgress&&card.hasSemanticFinal?<button className="btn mini"
        disabled={busy||!canWork||!['ready','reviewed'].includes(card.state)||['approved','cancelled'].includes(current.status)}
        onClick={()=>safe('review_card',{batchId:current.id,cardKey:card.cardKey,generation:current.generation})}>Итог карточки проверен</button>:null
      }
      {current.kind==='content'&&card.result&&!opensContentInCard?<button className="btn mini" disabled={busy||!canReviewContent}
          onClick={()=>openContentReview(current,card)}>Проверить и исправить контент</button>:null}
    </div>
  </div>;
  const fileButtons=file=><div className="cw-file" key={file.id}><div><strong>{file.name}</strong><p>Версия {file.version} · <Status value={file.status}/></p></div><div className="task-batch-actions">
    <button className="btn mini" onClick={()=>download(file.id)}>Скачать</button>
    {file.kind==='semantic'&&file.current&&(file.layoutVersion||0)<4&&canWork&&current.status!=='cancelled'?
      <button className="btn mini" disabled={busy||current.cards.some(c=>!c.reviewed)}
        onClick={()=>act('export_files',{batchId:current.id}).then(result=>download(result.fileIds[0])).catch(()=>{})}>Обновить и скачать XLSX</button>:null}
    {data.canManage&&file.current?<><button className="btn mini" disabled={busy} onClick={()=>act('mail_draft',{fileId:file.id}).then(value=>setMail({...value,requestId:id()})).catch(()=>{})}>Письмо клиенту</button>
      {file.status!=='approved'&&file.status!=='superseded'?<>
        <button className="btn mini" disabled={busy} onClick={()=>setIncoming({file,body:'',preview:null})}>Клиент внёс правки</button>
        <button className="btn mini primary" disabled={busy} onClick={()=>safe('approve_file',{fileId:file.id})}>Принять без изменений</button>
      </>:null}</>:null}
  </div></div>;
  return <section className="workspace-strip cw-workspace">
    <div className="strip-head"><div><h2>{mode==='periods'?'Периоды, план и задачи':'Наборы СЯ и контента'}</h2><p>План → подготовка СЯ → проверка → клиентское согласование → контент.</p></div>
      <div className="task-batch-actions"><button className="btn" onClick={()=>location.assign('/?screen=calendar')}>Календарь нагрузки</button>
      {data.canManage&&mode==='periods'?<button className="btn primary" onClick={()=>setCreate({kind:'plan'})}>Создать период и план</button>:null}
      </div></div>
    <ErrorNote error={error||listError}/>
    {mode==='periods'&&plans.length?<div className="cw-plans">{plans.map(plan=><article className="cw-plan" key={plan.id}>
      <div className="strip-head"><div><h3>{plan.title}</h3><p>{plan.start} — {plan.end} · {plan.cardKeys.length} карточек · версия {plan.version}</p></div><Status value={plan.status} label={plan.status==='approved'?'Клиент согласовал план':'План ждёт подтверждения'}/></div>
      <p>{plan.tasks.map(t=>t.label).join(' · ')}</p><div className="task-batch-actions">
        <button className="btn mini" onClick={()=>location.assign('/?screen=calendar&calendarAssignee='+encodeURIComponent(plan.assignee)+'&calendarPeriod='+encodeURIComponent(plan.id)+'&calendarDate='+encodeURIComponent(plan.start))}>Распределить задачи по дням</button>
        <button className="btn mini" disabled={busy} onClick={()=>act('export_plan',{periodId:plan.id}).then(r=>download(r.fileId)).catch(()=>{})}>Скачать PDF плана</button>
        {data.canManage&&onExportReport?<button className="btn mini" disabled={plan.end>=today()} title="Доступен после окончания периода" onClick={()=>onExportReport(plan)}>Итоговый отчёт</button>:null}
        {data.canManage?<button className="btn mini" onClick={()=>setCreate({kind:'plan',plan})}>Изменить план</button>:null}
        {data.canManage&&plan.status!=='approved'?<button className="btn mini" onClick={()=>setApproval({plan,day:today(),proof:null,comment:''})}>Клиент согласовал план</button>:null}
        {plan.approval?.proof?<a className="btn mini" href={endpoint+'/proof?portal_id='+portal.id+'&periodId='+plan.id}>Подтверждение клиента</a>:null}
        {data.canManage?<button className="btn mini" disabled={busy} onClick={()=>act('export_plan',{periodId:plan.id}).then(r=>act('mail_draft',{fileId:r.fileId})).then(value=>setMail({...value,requestId:id()})).catch(()=>{})}>Письмо с планом</button>:null}
      </div>{plan.versions?.length>1?<details><summary>Предыдущие версии плана</summary>{plan.versions.filter(v=>v.version!==plan.version).map(v=><p key={v.version}>Версия {v.version} {v.pdfId?<button className="btn mini" onClick={()=>download(v.pdfId)}>PDF</button>:null} {v.proof?<a className="btn mini" href={endpoint+'/proof?portal_id='+portal.id+'&periodId='+plan.id+'&version='+v.version}>Подтверждение</a>:null}</p>)}</details>:null}<p className="status-note">Подбор СЯ начинается при создании периода. Автоматическая работа модели не занимает 8 часов специалиста.</p>
      <div className="cw-plan-task-list">{batches.filter(b=>b.periodId===plan.id&&b.planVersion===plan.version).map(b=><div className="cw-plan-task-row" key={b.id}><div><button className="btn" onClick={()=>choose(b)}>{workflowTaskTitle(b)} · {labels[b.status]||b.status}</button><p>{[...b.schedule.map(s=>s.day+' · '+s.minutes+' мин'),...(b.plannedDays||[]).map(s=>s.day+' · нужно оценить')].join('; ')||'День выполнения пока не назначен'}</p></div>{data.canManage&&!['approved','cancelled','archived'].includes(b.status)?<button className="btn mini primary" onClick={()=>setPlanning({task:{...b,title:workflowTaskTitle(b),portalId:portal.id,project:portal.name,marketplace:portal.marketplace,periodStart:plan.start,periodEnd:plan.end},day:today()<plan.start?plan.start:today()>plan.end?plan.end:today()})}>Назначить день</button>:null}{data.canManage?(b.plannedDays||[]).map(slot=><button className="btn mini" key={slot.id} onClick={()=>setPlanning({task:{...b,title:workflowTaskTitle(b),portalId:portal.id,project:portal.name,marketplace:portal.marketplace,periodStart:plan.start,periodEnd:plan.end},day:slot.day,slot:{...slot,plannedOnly:true}})}>Перенести {slot.day}</button>):null}</div>)}</div>
    </article>)}</div>:null}
    <div className="cw-task-grid">{batches.filter(b=>b.status!=='archived'&&(mode!=='periods'||!b.periodId)).map(b=><button key={b.id} className={'cw-task '+(selected===b.id?'selected':'')} aria-pressed={selected===b.id} onClick={()=>choose(b)}>
      <strong>{workflowTaskTitle(b)}</strong><span>{b.cards.length} карточек · {data.people.find(p=>p.login===b.assignee)?.name||b.assignee}</span>
      {b.kind==='semantic'?<small>С итоговым СЯ: {b.cards.filter(card=>card.hasSemanticFinal).length} из {b.cards.length}</small>:null}
      <Status value={b.status}/><small>{workflowCalendarLabel(b)}</small><small>{b.schedule.length?b.schedule.reduce((n,r)=>n+r.minutes,0)+' мин запланировано':'Нужно оценить длительность'}</small>
    </button>)}</div>
    {!batches.length?<p className="cw-empty">{mode==='tasks'&&plans.length?'Запланированные работы остаются в периоде. Здесь они появятся после запуска работы.':'Создайте период с выбранными карточками или выберите товары → «Взять в работу». Задачу можно создать без добавления в план работ.'}</p>:null}
    {shownTask?<article className="cw-detail" aria-busy={!current&&!detailError?true:undefined}>
      <div className="strip-head"><div><h2>{workflowTaskTitle(shownTask)}</h2><p>{shownTask.cards.length} карточек · исполнитель {data.people.find(person=>person.login===shownTask.assignee)?.name||shownTask.assignee}</p></div><Status value={shownTask.status}/></div>
      <p className="status-note cw-calendar-state">{workflowCalendarLabel(shownTask)}</p>
      <ErrorNote error={detailError}/>
      {current?<>
      {current.kind==='content'&&current.parentId?<p className="status-note">СЯ: {parentSemantic?.title||current.parentId}. {current.usesInternalSemantic?'Используется сохранённое итоговое СЯ. Согласование СЯ доступно в исходной задаче.':'Обычный запуск использует согласованный файл СЯ.'}</p>:null}
      <div className="task-batch-actions">
        {canReassign?<button className="btn" disabled={busy||['collecting','generating'].includes(current.status)}
          onClick={()=>{setError('');setAssignment({batchId:current.id,generation:current.generation,previousAssignee:current.assignee,assignee:''})}}>Сменить исполнителя</button>:null}
        {semanticProgress?.pending.length?<button className="btn primary" onClick={()=>openWorkflowCard(semanticProgress.pending[0],semanticProgress.pending)}>Проверять карточки по порядку</button>:null}
        {firstContentCard?<button className="btn primary" disabled={busy} onClick={()=>openContentReview(current,firstContentCard)}>Проверять контент по порядку</button>:null}
        {canWork&&!['approved','cancelled'].includes(current.status)?<>
          <button className="btn primary" disabled={busy||['collecting','generating','awaiting_semantic'].includes(current.status)||!current.cards.some(c=>['queued','failed','cancelled','empty'].includes(c.state))} onClick={()=>safe('start',{batchId:current.id})}>{current.kind==='semantic'?'Запустить / продолжить подбор по набору':current.kind==='content'?'Работать · переоптимизировать набор':'Работать'}</button>
          <button className="btn" disabled={busy} onClick={()=>safe('cancel',{batchId:current.id})}>Отменить</button>
        </>:canWork&&current.status==='cancelled'?<button className="btn" disabled={busy} onClick={()=>safe('start',{batchId:current.id})}>Продолжить</button>:null}
        {canWork&&current.kind!=='work'?<button className="btn" disabled={busy||current.cards.some(c=>!c.reviewed)||current.status==='approved'} onClick={()=>safe('export_files',{batchId:current.id})}>Подготовить файл и передать аккаунту</button>:null}
        {canStartFromSavedSemantic?<button className="btn" disabled={busy||!savedSemanticComplete}
          onClick={()=>safe('start',{batchId:current.id,useSavedSemantic:true})}>Начать по итоговому СЯ без согласования</button>:null}
        {contentTasks.map(task=><button className="btn" key={task.id} onClick={()=>choose(task)}>Открыть: {workflowTaskTitle(task)}</button>)}
        {current.kind==='semantic'&&canWork&&current.status!=='cancelled'?<button className="btn" onClick={()=>setCreate({kind:'content',parentId:current.id,assignee:current.assignee})}>{contentTasks.length?'Создать ещё задачу на контент':'Создать задачу на контент'}</button>:null}
        {canWork&&current.kind==='content'&&current.cards.some(c=>c.result)&&!['generating','awaiting_semantic'].includes(current.status)?<button className="btn" disabled={busy} onClick={()=>safe('regenerate',{batchId:current.id})}>Переоптимизировать набор · новая версия</button>:null}
        {canWork&&current.kind==='work'&&current.status!=='approved'?<button className="btn" disabled={busy} onClick={()=>safe('start',{batchId:current.id,complete:true})}>Работа выполнена</button>:null}
      </div><ErrorNote error={current.error}/>
      {canStartFromSavedSemantic&&!savedSemanticComplete?<p className="status-note">Для запуска сохраните итоговое СЯ по всем карточкам исходной задачи.</p>:null}
      {!current.schedule.length&&canWork?<p className="status-note">Перед проверкой карточек назначьте длительность задачи в календаре.</p>:null}
      <ScheduleForm batch={current} busy={busy||!canWork} onRemove={p=>safe('unschedule',p)}/>
      {semanticProgress?<div className="cw-card-list">
        <p className="status-note">Проверено для клиентского файла: {current.cards.filter(card=>card.reviewed).length} из {current.cards.length}.</p>
        <details>
          <summary>С итоговым СЯ · {semanticProgress.finalized.length}</summary>
          <p className="status-note">Подтвердите проверку карточек, чтобы сохранённое СЯ попало в файл.</p>
          {semanticProgress.finalized.map(card=>renderCard(card,semanticProgress.finalized))}
          {!semanticProgress.finalized.length?<p>Итоговое СЯ пока не добавлено ни для одной карточки.</p>:null}
        </details>
        <h3>Без итогового СЯ · {semanticProgress.pending.length}</h3>
        {semanticProgress.pending.map(card=>renderCard(card,semanticProgress.pending))}
      </div>:<div className="cw-card-list">{current.cards.map(card=>renderCard(card))}</div>}
      {current.files.map(fileButtons)}
      </>:!detailError?<p className="status-note" role="status">Загружаем задачу…</p>:null}
    </article>:<ErrorNote error={detailError}/>}
    {batches.some(b=>b.status==='archived')?<details><summary>Задачи прежних версий плана</summary>{batches.filter(b=>b.status==='archived').map(b=><button className="btn mini" key={b.id} onClick={()=>choose(b)}>{workflowTaskTitle(b)} · план v{b.planVersion}</button>)}</details>:null}
    {data.deliveries?.length?<details className="cw-deliveries"><summary>История уведомлений и писем</summary>{data.deliveries.map(d=><article key={d.id}>
      <strong>{d.kind==='bitrix'?'Внутреннее уведомление Б24':'Письмо клиенту'} · {d.kind==='bitrix'&&d.status==='sent'?'Передано в Б24':labels[d.status]||d.status}</strong>
      <p>{workflowDeliveryText(d)}</p>
      <p>{d.automatic?'Сервис автоматически':d.actorName||d.actor||'Автор не указан'} → {d.recipientName||d.recipient||'Получатель не указан'}{d.bitrixUserId?' · Б24 ID '+d.bitrixUserId:''}</p>
      <p><time>{new Date((d.status==='sent'?d.updated_at:d.created_at).replace(' ','T')+'Z').toLocaleString('ru-RU',{timeZone:'Europe/Moscow'})} МСК</time>{d.generation?' · Версия результата '+d.generation:''}{d.previousGeneration?' · Предыдущая версия результата':''}</p>
      {d.batchTitle?<p>Задача: {d.batchTitle}</p>:null}<ErrorNote error={d.error}/>
    </article>)}</details>:null}
    {data.events.length?<details className="cw-events"><summary>История: файлы, передачи и согласование</summary>{data.events.map(e=><p key={e.id}><time>{new Date(e.created_at.replace(' ','T')+'Z').toLocaleString('ru-RU',{timeZone:'Europe/Moscow'})} МСК</time> · {e.actor||'Сервис'} · {eventLabel(e.action)} {e.action==='task_reassigned'?e.details.previousAssignee+' → '+e.details.assignee:e.details.name||e.details.version&&'· версия '+e.details.version||''}</p>)}</details>:null}
    {create?<CreateWorkflow portal={portal} error={error} data={data} cards={cards} initial={create} busy={busy} onClose={()=>setCreate(null)} onSubmit={async (payload,notice)=>{try{const r=await act(create.kind==='plan'?(create.plan?'revise_plan':'create_plan'):create.kind==='content'?'content_task':'standalone',payload);setCreate(null);if(notice)onNotice?.(notice);if(create.kind==='plan'&&r.periodId){setSelected('');return}if(r.batchId)setSelected(r.batchId)}catch{}}}/>:null}
    {planning?<DayDialog value={planning} apiRequest={apiRequest} onClose={()=>setPlanning(null)} onSaved={()=>{setPlanning(null);reload().catch(e=>setError(e.message))}}/>:null}
    {assignment?<Modal title="Сменить исполнителя" onClose={()=>{if(!busy)setAssignment(null)}}><form onSubmit={saveAssignment}>
      <p className="status-note">Новый исполнитель получит задачу с результатами и запланированными днями.</p>
      {assignmentPeople.length?<label className="field-label">Новый исполнитель<select required value={assignment.assignee}
        onChange={event=>{setError('');setAssignment({...assignment,assignee:event.target.value,conflictDay:''})}}>
        <option value="">Выберите исполнителя</option>
        {assignmentPeople.map(person=><option key={person.login} value={person.login}>{person.name}</option>)}
      </select></label>:<p className="status-note">Дайте другому специалисту доступ к кабинету в настройках команды.</p>}
      {assignment.conflictDay?<p className="status-note">Конфликт на {assignment.conflictDay}</p>:null}
      <ErrorNote error={error}/>
      <button className="btn primary" disabled={busy||!assignment.assignee}>Передать задачу</button>
    </form></Modal>:null}
    {approval?<Modal title={'Клиент согласовал план · версия '+approval.plan.version} onClose={()=>setApproval(null)}><form onSubmit={async e=>{e.preventDefault();try{await act('approve_plan',{periodId:approval.plan.id,version:approval.plan.version,day:approval.day,proof:approval.proof,comment:approval.comment});setApproval(null)}catch{}}}>
      <label className="field-label">Дата согласования<input type="date" required value={approval.day} onChange={e=>setApproval({...approval,day:e.target.value})}/></label>
      <label className="field-label">Подтверждение клиента · до 2 МБ<input type="file" required onChange={async e=>{try{if(e.target.files[0])setApproval({...approval,proof:await attachment(e.target.files[0])})}catch(e){setError(e.message)}}}/></label>
      <label className="field-label">Комментарий<textarea value={approval.comment} onChange={e=>setApproval({...approval,comment:e.target.value})}/></label>
      <ErrorNote error={error}/><button className="btn primary" disabled={busy||!approval.proof}>Сохранить подтверждение</button></form></Modal>:null}
    {editor?<Modal key={editor.card.cardKey} title={'Проверка · '+editor.card.title} onClose={()=>{if(!busy)setEditor(null)}}><form onSubmit={saveContentReview}>
      <WorkflowContentFields editor={editor} base={base} apiRequest={apiRequest} onChange={content=>setEditor({...editor,content})}/>
      <ErrorNote error={error}/>
      <div className="task-batch-actions">
        {nextContentCard?<button className="btn primary" type="submit" value="next" disabled={busy}>Сохранить и следующая</button>:null}
        <button className={nextContentCard?'btn':'btn primary'} type="submit" disabled={busy}>Проверено · сохранить</button>
      </div></form></Modal>:null}
    {mail?<Modal title="Письмо клиенту на согласование" onClose={()=>setMail(null)}><MailComposer draft={mail} portalId={portal.id} apiRequest={apiRequest} onClose={()=>setMail(null)} onSent={reload}/></Modal>:null}
    {incoming?<Modal title="Клиент внёс правки" onClose={()=>setIncoming(null)}><p>{incoming.file.name}. Загрузите возвращённый XLSX из этой задачи.</p>
      <input type="file" accept=".xlsx" onChange={async e=>{try{const file=e.target.files[0];if(!file)return;const value=await attachment(file,8*1024*1024);const body=value.dataUrl.split(',')[1];const preview=await act('import_preview',{fileId:incoming.file.id,body});setIncoming({...incoming,body,preview})}catch(e){setError(e.message)}}}/>
      {incoming.preview?<><p>Изменений: {incoming.preview.changeCount}. {incoming.preview.rejected?'Есть отказы: результат вернётся на доработку.':''}</p>
        <div className="cw-import-changes">{incoming.preview.changes.map((c,i)=><p key={i}>{c.cardKey}: {c.before} → {c.after}</p>)}</div>
        <button className="btn primary" disabled={busy} onClick={()=>act('import_apply',{fileId:incoming.file.id,body:incoming.body,previewHash:incoming.preview.hash}).then(()=>setIncoming(null)).catch(()=>{})}>Применить показанные изменения</button></>:null}<ErrorNote error={error}/></Modal>:null}
    {suggestions?<Modal title="Лимит рабочего дня превышен" onClose={()=>setSuggestions(null)}><p>Занято {suggestions.used} мин, нужно ещё {suggestions.requested} мин. Лимит 480 мин.</p>
      {suggestions.suggestions?.length?<><p>Перенести на свободный день:</p>{suggestions.suggestions.map(s=><button className="btn" key={s.day} disabled={busy} onClick={()=>act('schedule',{batchId:suggestions.batchId,day:s.day,minutes:suggestions.minutes,moveFrom:suggestions.day}).then(()=>setSuggestions(null)).catch(()=>{})}>{s.day} · свободно {s.free} мин</button>)}</>:<p>В пределах периода подходящего дня нет. Разделите работу или скорректируйте даты периода.</p>}</Modal>:null}
  </section>;
}

function Modal({title,onClose,children}){return <div className="modal-backdrop" role="dialog" aria-modal="true"><section className="modal cw-modal"><div className="modal-head"><h2>{title}</h2><button className="btn mini" onClick={onClose} aria-label="Закрыть">×</button></div><div className="modal-body">{children}</div></section></div>}
function CreateWorkflow({portal,data,cards,initial,error,busy,onClose,onSubmit}){
  const [form,setForm]=useState({requestId:id(),title:'',customerTitle:initial.plan?.presentation?.customer||portal.name||'',managerName:initial.plan?.presentation?.manager?.name||(data.people.find(p=>p.login===data.team.manager)?.name)||'',managerPhone:initial.plan?.presentation?.manager?.phone||'',managerEmail:initial.plan?.presentation?.manager?.email||'',taskDescriptions:Object.fromEntries((initial.plan?.tasks||[]).map(t=>[t.key,t.description||''])),start:today(),end:shift(today(),29),tasks:['semantic_core_collection','content'],cardKeys:[],assignee:initial.assignee||data.team.tech||(data.people.find(p=>p.login===data.login&&p.canExecute)||data.people.find(p=>p.canExecute))?.login||'',contact:data.contact,parentId:initial.parentId,fields:['title','characteristics','description'],...(initial.plan?{...initial.plan,periodId:initial.plan.id,tasks:initial.plan.tasks.map(t=>t.key)}:{})});
  const [search,setSearch]=useState('');
  const [cardNumbers,setCardNumbers]=useState('');
  const matching=matchWorkflowCards(cards,cardNumbers);
  const combinedKeys=[...new Set([...form.cardKeys,...matching.cardKeys])];
  const unresolved=initial.kind!=='content'&&matching.cardKeys.some(key=>!form.cardKeys.includes(key));
  const selection={requestedCount:matching.tokens.length,missingIds:matching.missing,ambiguousIds:matching.ambiguous};
  const selectionIssues=cardSelectionIssues(selection);
  const defaultTitle=initial.kind==='content'?workflowContentTaskTitle(form.fields):'';
  function submit(event) {
    event.preventDefault();
    if (unresolved) return;
    const notice=selectionIssues?cardSelectionSummary('Из списка добавлено',matching.cardKeys.length,selection):'';
    onSubmit({...form,title:form.title.trim()||defaultTitle,tasks:form.tasks.map(key=>({key,description:form.taskDescriptions[key]||data.taskDescriptions?.[key]||''}))},notice);
  }
  const set=(key,value)=>setForm(f=>({...f,[key]:value}));
  const toggle=(key,value)=>{
    let next=form[key].includes(value)?form[key].filter(v=>v!==value):[...form[key],value];
    if(key==='tasks'&&!form.tasks.includes(value)){if(value==='content')next=next.filter(v=>!['optimized_product_title','optimized_characteristics','optimized_description'].includes(v));else if(['optimized_product_title','optimized_characteristics','optimized_description'].includes(value))next=next.filter(v=>v!=='content')}
    set(key,next);
  };
  return <Modal title={initial.kind==='plan'?(initial.plan?'Новая версия плана':'Новый период и план'):initial.kind==='content'?'Контент по этому набору СЯ':'Набор СЯ без периода'} onClose={onClose}><form onSubmit={submit}>
    <label className="field-label">Название<input value={form.title} onChange={e=>set('title',e.target.value)} placeholder={defaultTitle||'Работы на отчётный период'}/></label>
    <label className="field-label">Исполнитель<select required value={form.assignee} onChange={e=>set('assignee',e.target.value)}>{data.people.filter(p=>p.canExecute&&(initial.kind!=='content'||data.canManage||p.login===data.login)).map(p=><option key={p.login} value={p.login}>{p.name}</option>)}</select></label>
    {initial.kind==='plan'?<><label className="field-label">Название клиента в PDF<input value={form.customerTitle} onChange={e=>set('customerTitle',e.target.value)} placeholder="Организация или имя клиента" maxLength="180"/></label><div className="form-two"><label className="field-label">Начало<input type="date" required value={form.start} onChange={e=>set('start',e.target.value)}/></label><label className="field-label">Окончание<input type="date" required value={form.end} min={form.start} onChange={e=>set('end',e.target.value)}/></label></div>
      <fieldset><legend>Контакты клиента</legend>{[['name','Контактное лицо'],['email','Email'],['phone','Телефон']].map(([key,label])=><label className="field-label" key={key}>{label}<input required type={key==='email'?'email':'text'} value={form.contact?.[key]||''} onChange={e=>set('contact',{...form.contact,[key]:e.target.value})}/></label>)}</fieldset>
      <details><summary>Менеджер на контактной странице PDF</summary><p className="status-note">Имя берётся из команды кабинета. Укажите рабочие контакты менеджера; пустые телефон и email заменяются общими контактами агентства.</p><label className="field-label">Имя менеджера в PDF<input value={form.managerName} maxLength={160} onChange={e=>set('managerName',e.target.value)}/></label><div className="form-two"><label className="field-label">Телефон менеджера в PDF<input type="tel" value={form.managerPhone} maxLength={80} onChange={e=>set('managerPhone',e.target.value)}/></label><label className="field-label">Email менеджера в PDF<input type="email" value={form.managerEmail} maxLength={180} onChange={e=>set('managerEmail',e.target.value)}/></label></div></details>
      <details open><summary>Работы на период</summary><div className="cw-options">{Object.entries(data.taskOptions).map(([key,label])=><label key={key}><input type="checkbox" checked={form.tasks.includes(key)} onChange={()=>toggle('tasks',key)}/>{label}</label>)}</div></details><details><summary>Пояснения к работам для PDF</summary><p className="status-note">Готовые пояснения подставляются из исходного файла. При необходимости их можно отредактировать. Новые пояснения автоматически не сочиняются.</p><p className="status-note">Источник: {data.taskDescriptionsSource}</p>{form.tasks.map(key=><label className="field-label" key={key}>{data.taskOptions[key]||key}<textarea value={form.taskDescriptions[key]||data.taskDescriptions?.[key]||''} maxLength="1600" onChange={e=>set('taskDescriptions',{...form.taskDescriptions,[key]:e.target.value})} placeholder="Пояснение к этой работе в загруженном исходнике отсутствует"/></label>)}</details></>:null}
    {initial.kind==='content'?<div className="cw-options">{[['title','Наименование'],['characteristics','Характеристики'],['description','Описание']].map(([key,label])=><label key={key}><input type="checkbox" checked={form.fields.includes(key)} onChange={()=>toggle('fields',key)}/>{label}</label>)}</div>:<>
      <h3>Карточки набора · выбрано {form.cardKeys.length}</h3><input aria-label="Поиск карточек для плана" value={search} onChange={e=>setSearch(e.target.value)} placeholder="Артикул или название"/>
      <div className="cw-card-numbers"><label className="field-label">Номера или артикулы карточек<textarea aria-label="Номера или артикулы карточек" rows={3} maxLength={30000} value={cardNumbers} onChange={e=>setCardNumbers(e.target.value)} placeholder="Вставьте столбец из Excel или список через запятую"/></label>
        <p className="status-note">WB: nmID или артикул продавца. Ozon: SKU, Ozon ID или offer ID. Разделяйте номера переносом строки, запятой или точкой с запятой.</p>
        {matching.tokens.length?<div aria-live="polite"><p>{cardSelectionSummary('Найдено',matching.cardKeys.length,selection)}</p>
          {matching.ambiguous.length?<p className="status-note">Чтобы добавить карточку с совпадающим артикулом, отметьте её галочкой.</p>:null}
          {combinedKeys.length>200?<p className="form-error">Получается {combinedKeys.length} карточек. В одном плане можно выбрать до 200. Сократите список.</p>:null}
          <div className="task-batch-actions"><button className="btn mini" type="button" disabled={!matching.cardKeys.length||combinedKeys.length>200} onClick={()=>set('cardKeys',combinedKeys)}>Добавить найденные в набор</button><button className="btn mini" type="button" onClick={()=>setCardNumbers('')}>Очистить список номеров</button></div>
          {unresolved?<p className="status-note">Перед созданием добавьте найденные карточки в набор.</p>:null}
        </div>:null}
      </div>
      <div className="task-batch-actions"><button className="btn mini" type="button" onClick={()=>set('cardKeys',cards.slice(0,200).map(keyOf))}>{cards.length>200?'Выбрать первые 200':'Выбрать все'}</button><button className="btn mini" type="button" onClick={()=>set('cardKeys',[])}>Снять выбор</button></div>
      <div className="cw-card-picker">{cards.filter(c=>(c.title+' '+[...workflowCardIdentifiers(c)].join(' ')).toLowerCase().includes(search.toLowerCase())).map(card=><label key={keyOf(card)}><input type="checkbox" checked={form.cardKeys.includes(keyOf(card))} disabled={form.cardKeys.length>=200&&!form.cardKeys.includes(keyOf(card))} onChange={()=>toggle('cardKeys',keyOf(card))}/><span>{card.title}<small>{[...new Set([keyOf(card),card.vendorCode,card.offerId,card.offer_id].filter(Boolean))].join(' · ')}</small></span></label>)}</div></>}
    <p className="status-note">{initial.kind==='content'?'Задача использует тот же набор карточек. Способ запуска можно выбрать после создания.':'Подбор запросов начнётся на сервере для выбранного набора после создания. Можно закрыть страницу.'}</p>
    {initial.plan?<p className="status-note">Новая версия потребует повторного подтверждения клиента. Результаты и файлы сохранятся в истории. Подходящие записи календаря перенесутся, остальные освободятся.</p>:null}
    <ErrorNote error={error}/><button className="btn primary" disabled={busy||unresolved||(initial.kind!=='content'&&!form.cardKeys.length)||(initial.kind==='plan'&&!form.tasks.length)||(initial.kind==='content'&&!form.fields.length)}>{busy?'Сохраняем…':initial.plan?'Сохранить новую версию':'Создать'}</button>
  </form></Modal>;
}

function ScheduleForm({batch,busy,onRemove}){
  return <details className="cw-schedule"><summary>Плановая длительность · {batch.schedule.length?batch.schedule.reduce((v,s)=>v+s.minutes,0)+' мин':'нужно оценить'}</summary>
    {batch.plannedDays?.length?<p className="status-note">Аккаунт назначил дни: {batch.plannedDays.map(s=>s.day).join(', ')}. Нужно оценить длительность.</p>:null}
    <p className="status-note">Перетащите задачу в свободную ячейку календаря и выберите длительность. Дата и начало берутся из точки размещения.</p>
    <a className="btn" href={workflowCalendarTaskHref(batch)}>Открыть календарь</a>
    {batch.schedule.map(s=><p key={s.id}>{s.day} · {s.minutes} мин <button className="btn mini" disabled={busy} onClick={()=>onRemove({batchId:batch.id,scheduleId:s.id})}>Убрать</button></p>)}
  </details>;
}

const eventLabel=action=>({task_day_assigned:'Аккаунт назначил день задачи',task_day_removed:'Назначение дня снято',content_regenerated:'Создана новая версия контента',content_started_from_saved_semantic:'Контент запущен по сохранённому СЯ до согласования',plan_revised:'План изменён, требуется новое подтверждение',plan_created:'План создан',plan_approved:'Клиент согласовал план',plan_pdf_created:'PDF плана подготовлен',task_created:'Задача создана',task_started:'Задача запущена',task_cancelled:'Задача отменена',task_scheduled:'Назначено время',task_reassigned:'Сменился исполнитель',schedule_removed:'Время освобождено',card_reviewed:'Карточка проверена',file_created:'Файл подготовлен',file_approved:'Клиент принял файл',file_returned:'Применены клиентские правки',account_downloaded:'Аккаунт забрал файл',file_downloaded:'Файл скачан',mail_queued:'Письмо поставлено в очередь',crm_deal_linked:'Кабинет связан со сделкой Б24',crm_deal_unlinked:'Привязка сделки снята',crm_mail_sent:'Письмо передано в Б24',mail_sent:'Письмо принято почтовым сервером',bitrix_sent:'Уведомление Б24 доставлено'})[action]||action;

export function ContentWorkflowSettings({apiRequest}){
  const [data,setData]=useState(null),[error,setError]=useState(''),[busy,setBusy]=useState(false);
  useEffect(()=>{apiRequest(endpoint+'/settings').then(setData).catch(e=>setError(e.message))},[]);
  async function save(payload){setBusy(true);setError('');try{setData(await apiRequest(endpoint+'/settings',{method:'POST',body:JSON.stringify(payload)}))}catch(e){setError(e.message)}finally{setBusy(false)}}
  return <section className="panel cw-settings"><h2>Клиентские письма и исполнители</h2><p>Почта работает через существующий вебхук Б24 с правом «CRM». Пароли SMTP/IMAP в сервисе не нужны. Ящик подключается к CRM в самом Б24; сделка выбирается в кабинете → «Почта».</p><ErrorNote error={error}/>
    <details><summary>Б24 и рабочие дни команды</summary><button className="btn" disabled={busy} onClick={()=>save({action:'retry_blocked_bitrix'})}>Повторить уведомления, ожидавшие настройки</button><p>Укажите действительный ID сотрудника в Б24. По этому ID аккаунт видит свои сделки воронки «Аккаунтинг», а специалист получает уведомления. Рабочая неделя по умолчанию — понедельник–пятница.</p>{data?.people.map(person=><PersonSettings key={person.login} person={person} busy={busy} onSave={p=>save({action:'person',...p})}/>)}</details>
  </section>;
}
function PersonSettings({person,busy,onSave}){
  const [bitrixId,setBitrix]=useState(person.bitrixId||''),[weekdays,setDays]=useState(person.weekdays);
  return <form className="cw-person" onSubmit={e=>{e.preventDefault();onSave({login:person.login,bitrixId,weekdays})}}><strong>{person.name}</strong><input type="number" aria-label={'ID Б24 · '+person.name} placeholder="ID Б24" min="1" value={bitrixId} onChange={e=>setBitrix(e.target.value)}/><div className="cw-options">{['Пн','Вт','Ср','Чт','Пт','Сб','Вс'].map((day,i)=><label key={day}><input type="checkbox" checked={weekdays.includes(i)} onChange={()=>setDays(v=>v.includes(i)?v.filter(n=>n!==i):[...v,i])}/>{day}</label>)}</div><button className="btn mini" disabled={busy||!weekdays.length}>Сохранить сотрудника</button></form>;
}

export function LegacySemanticBatchButton({portalId,group,apiRequest}){
  const [busy,setBusy]=useState(false),[error,setError]=useState('');
  async function start(){
    setBusy(true);setError('');
    try{
      const cardKeys=[...new Set((group.tasks||[]).map(task=>String(task.cardKey||task.nmID||task.sku||'')).filter(Boolean))];
      const bytes=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(cardKeys.slice().sort().join('|')+'|'+(group.batchId||group.key)));
      const requestId='legacy-'+[...new Uint8Array(bytes)].map(v=>v.toString(16).padStart(2,'0')).join('');
      const value=await apiRequest(endpoint,{method:'POST',body:JSON.stringify({action:'standalone',portalId,requestId,legacyGroupKey:group.key,cardKeys,title:group.title||group.batchTitle||'СЯ по набору карточек'})});
      window.dispatchEvent(new CustomEvent('opticards-open-workflow',{detail:{portalId,batchId:value.batchId}}));
      document.querySelector('.cw-workspace')?.scrollIntoView({behavior:'smooth',block:'start'});
    }catch(e){setError(e.message)}finally{setBusy(false)}
  }
  if(group.type!=='semantic')return null;
  return <div><button className="btn" disabled={busy||!group.tasks?.length} onClick={start}>{busy?'Ставим в очередь…':'Подобрать запросы по всем карточкам'}</button><ErrorNote error={error}/></div>;
}
