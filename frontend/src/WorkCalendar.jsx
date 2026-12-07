import {useCallback, useEffect, useRef, useState} from 'react';
import {ArrowUpRight, CalendarDays, ChevronLeft, ChevronRight, Clock3, GripVertical, Search, Users, X} from 'lucide-react';
import './workCalendar.css';
import {workflowTaskTitle} from './workflowPresentation';

const api='/api/content-workflow';
const today=()=>new Intl.DateTimeFormat('sv-SE',{timeZone:'Europe/Moscow'}).format(new Date());
const shift=(day,n)=>{const d=new Date(day+'T12:00:00Z');d.setUTCDate(d.getUTCDate()+n);return d.toISOString().slice(0,10)};
const monday=day=>shift(day,-(new Date(day+'T12:00:00Z').getUTCDay()+6)%7);
const date=(day,options)=>new Intl.DateTimeFormat('ru-RU',{timeZone:'UTC',...options}).format(new Date(day+'T12:00:00Z'));
const clock=n=>String(Math.floor(n/60)).padStart(2,'0')+':'+String(n%60).padStart(2,'0');
const duration=n=>n?`${Math.floor(n/60)?Math.floor(n/60)+' ч':''}${n%60?' '+n%60+' мин':''}`.trim():'0 ч';
const initials=name=>name.trim().split(/\s+/).slice(0,2).map(x=>x[0]).join('');
const workLabel=task=>({semantic:'СЯ',content:'Контент',prices:'Цены',stocks:'Остатки'})[task.workType]||'';
const needsEstimate=task=>!task.schedule.length||task.schedule.some(s=>s.plannedOnly);
const pendingSlot=task=>task.schedule.find(s=>s.plannedOnly);
const taskIncludesDay=(task,day)=>!task.periodStart||(task.periodStart<=day&&day<=task.periodEnd);
const canPlaceTime=(task,data)=>task.canEdit&&(task.assignee===data.login||(!task.closed&&data.canScheduleForOthers===true));

function formatCalendarTasks(data){
  const withTitle=task=>({...task,title:workflowTaskTitle(task)});
  return {...data,tasks:data.tasks.map(withTitle),days:data.days.map(day=>({...day,tasks:day.tasks.map(withTitle)}))};
}

function taskCalendarDay(task, preferredDay, people){
  if(!task.periodStart)return preferredDay;
  const day=preferredDay<task.periodStart?task.periodStart:preferredDay>task.periodEnd?task.periodEnd:preferredDay;
  const weekdays=people.find(person=>person.login===task.assignee)?.weekdays;
  const offsets=[0,1,2,3,4,5,6,-1,-2,-3,-4,-5,-6];
  return offsets.map(offset=>shift(day,offset)).find(candidate=>taskIncludesDay(task,candidate)
    &&(!weekdays||weekdays.includes((new Date(candidate+'T12:00:00Z').getUTCDay()+6)%7)))||day;
}
function startDrag(event,task,slot){event.dataTransfer.setData('text/opticards-task',JSON.stringify({id:task.id,slot}));event.dataTransfer.effectAllowed='move';event.dataTransfer.setDragImage(event.currentTarget,15,15)}
function DragGrip({task}){return <span className="lc-grip" draggable="true" role="img" aria-label={'Перетащить задачу: '+task.title} title="Перетащить задачу"><GripVertical size={13}/></span>}
const status={planned:'В плане',draft:'В работе',collecting:'Подбор СЯ в фоне',review:'Проверить результат',partial:'Есть ошибки',awaiting_semantic:'Ожидает согласованного СЯ',generating:'Готовится контент',account_review:'У аккаунта',client_review:'Согласование клиента',approved:'Выполнено',done:'Завершено',submitted:'На согласовании',returned:'Возврат',changes_requested:'На доработке',later:'Отложено'};
const errors={workflow_window_too_short:'В выбранном окне недостаточно места. Перетащите задачу в другой свободный интервал.',workflow_day_already_estimated:'На этот день специалист уже назначил время. Сохранённая оценка остаётся в календаре.',workflow_invalid_time:'Выберите свободную ячейку рабочего дня.',workflow_time_overlap:'Это время уже занято. Перетащите задачу в свободный интервал.',workflow_day_overloaded:'Лимит 8 часов на этот день уже исчерпан. Выберите другой день.',workflow_nonworking_day:'Это нерабочий день специалиста. Выберите другой день.',workflow_outside_period:'Выберите день внутри отчётного периода задачи.',workflow_version_conflict:'План изменился. Обновите график и откройте актуальную задачу.',workflow_task_closed:'Задача уже завершена.',forbidden:'Нет доступа к изменению этой задачи.'};
const errorText=error=>errors[error]||'Не удалось сохранить. Обновите график и повторите.';
function entryFromUrl(){const p=new URLSearchParams(location.search);const day=p.get('calendarDate');return {assignee:p.get('calendarAssignee')||'',period:p.get('calendarPeriod')||'',task:p.get('calendarTask')||'',day:/^\d{4}-\d{2}-\d{2}$/.test(day||'')&&!Number.isNaN(new Date(day+'T12:00:00Z').valueOf())&&new Date(day+'T12:00:00Z').toISOString().slice(0,10)===day?day:today()}}

export function CalendarTaskFocus(){
  useEffect(()=>{
    if(!location.hash.startsWith('#calendar-task-'))return;
    const focus=()=>{let key;try{key=decodeURIComponent(location.hash.slice(1))}catch{return false}const target=document.getElementById(key);if(!target)return false;target.scrollIntoView({block:'center',behavior:'smooth'});target.setAttribute('tabindex','-1');target.focus({preventScroll:true});target.classList.add('calendar-task-focus');return true};
    if(focus())return;const observer=new MutationObserver(()=>{if(focus())observer.disconnect()});observer.observe(document.body,{childList:true,subtree:true});const timer=setTimeout(()=>observer.disconnect(),10000);return()=>{observer.disconnect();clearTimeout(timer)};
  },[]);return null;
}

export default function WorkCalendar({apiRequest}){
  const [entry]=useState(entryFromUrl),[start,setStart]=useState(()=>monday(entry.day)),[selectedDay,setSelectedDay]=useState(entry.day),[view,setView]=useState('week');
  const focusedTask=useRef(false);
  const [assignee,setAssignee]=useState(entry.assignee),[data,setData]=useState(null),[error,setError]=useState(''),[loading,setLoading]=useState(true),[refresh,setRefresh]=useState(0);
  const [query,setQuery]=useState(''),[editing,setEditing]=useState(null),[picker,setPicker]=useState(null),[placing,setPlacing]=useState(null),[focusPeriod,setFocusPeriod]=useState(entry.period);
  const rangeStart=view==='month'?monday(selectedDay.slice(0,7)+'-01'):start,rangeEnd=view==='month'?shift(rangeStart,41):shift(start,6);
  useEffect(()=>{const p=new URLSearchParams(location.search);for(const key of ['calendarAssignee','calendarPeriod','calendarTask','calendarDate'])p.delete(key);history.replaceState(history.state,'',location.pathname+(p.size?'?'+p:'')+location.hash)},[]);
  useEffect(()=>{let active=true,timer;setLoading(true);const poll=async()=>{try{const result=await apiRequest(api+'/calendar?start='+rangeStart+'&end='+rangeEnd+(assignee?'&assignee='+encodeURIComponent(assignee):''));if(active){setData(formatCalendarTasks(result));setError('')}}catch(e){if(active)setError(errorText(e.message))}finally{if(active){setLoading(false);timer=setTimeout(poll,15000)}}};poll();return()=>{active=false;clearTimeout(timer)}},[rangeStart,rangeEnd,assignee,refresh]);
  const changeWeek=useCallback(day=>{setStart(monday(day));setSelectedDay(day)},[]);
  useEffect(()=>{
    if(!entry.task||!data||focusedTask.current)return;
    focusedTask.current=true;
    const task=data.tasks.find(item=>item.id===entry.task);
    if(!task)return;
    const slot=pendingSlot(task);
    changeWeek(taskCalendarDay(task,slot?.day||task.schedule[0]?.day||entry.day,data.people));
    if(!task.closed&&canPlaceTime(task,data)&&needsEstimate(task)){
      setPlacing({...task,_placementSlot:slot});
      document.getElementById('lc-calendar-grid')?.scrollIntoView({block:'start'});
    }
  },[entry,data,changeWeek]);
  const navigate=n=>{if(view==='month'){const d=new Date(selectedDay.slice(0,7)+'-01T12:00:00Z');d.setUTCMonth(d.getUTCMonth()+n);changeWeek(d.toISOString().slice(0,10))}else changeWeek(shift(view==='day'?selectedDay:start,n*(view==='day'?1:7)))};
  const open=task=>location.assign(task.source==='workflow'?'/?portal='+task.portalId+'&tab=tasks&workflow='+encodeURIComponent(task.id):'/?portal='+task.portalId+'&tab=tasks#'+encodeURIComponent('calendar-task-'+task.groupKey));
  const matches=task=>[task.title,task.project,task.marketplace].join(' ').toLocaleLowerCase('ru').includes(query.trim().toLocaleLowerCase('ru'));
  const people=data?.people.filter(p=>data.assignee==='all'||p.login===data.assignee)||[],tasks=data?.tasks||[];
  const queue=tasks.filter(t=>!t.closed&&(canPlaceTime(t,data)?needsEstimate(t):!t.schedule.length)&&(!focusPeriod||t.periodId===focusPeriod)&&matches(t));
  const focusTask=tasks.find(t=>t.periodId===entry.period),focusPerson=data?.people.find(p=>p.login===data.assignee);
  const summaryStart=view==='day'?selectedDay:view==='month'?selectedDay.slice(0,7)+'-01':start;
  const summaryEnd=view==='day'?selectedDay:view==='month'?new Date(Date.UTC(Number(selectedDay.slice(0,4)),Number(selectedDay.slice(5,7)),0)).toISOString().slice(0,10):shift(start,6);
  const used=data?.days.filter(d=>d.day>=summaryStart&&d.day<=summaryEnd).reduce((sum,d)=>sum+d.used,0)||0;
  const scheduled=tasks.filter(t=>t.schedule.some(s=>s.day>=summaryStart&&s.day<=summaryEnd));
  function choosePlace(task,slot,day){
    const targetSlot=slot||pendingSlot(task);
    changeWeek(taskCalendarDay(task,day||targetSlot?.day||selectedDay,data.people));
    if(view==='month')setView('week');
    setPlacing({...task,_placementSlot:targetSlot});
    document.getElementById('lc-calendar-grid')?.scrollIntoView({behavior:'smooth',block:'start'});
  }
  function edit(value){
    const {task,slot}=value;
    if(!task.canEdit)return;
    if(!canPlaceTime(task,data)||value.kind==='day'){
      if(slot&&!slot.plannedOnly&&slot.minutes!=null){setError('Время этой задачи уже назначено специалистом. Перенос интервала выполняет сам специалист.');return}
      setEditing({...value,kind:'day'});
    }else if(!taskIncludesDay(task,value.day))choosePlace(task,slot,value.day);
    else if(value.startMinute==null&&slot?.startMinute==null){choosePlace(task,slot,value.day);setView('day')}
    else setEditing({...value,kind:'time',
      assigneeName:task.assignee!==data.login?(data.people.find(person=>person.login===task.assignee)?.name||task.assignee):''});
  }
  function assignDay(task){
    const slot=pendingSlot(task);
    edit({task,slot,day:taskCalendarDay(task,slot?.day||selectedDay,data.people),kind:'day'});
  }
  function pick(day,startMinute,windowEnd,login){
    if(placing&&placing.assignee===login)edit({task:placing,day,startMinute,windowEnd,slot:placing._placementSlot||pendingSlot(placing)});
    else setPicker({day,startMinute,windowEnd,assignee:login});
  }
  function saved(){setRefresh(n=>n+1);setPlacing(null);setEditing(null)}
  return <section className="load-calendar" aria-labelledby="calendar-title">
    <header className="lc-header"><div><p className="lc-eyebrow">РАБОЧИЙ ПЛАН · ВСЕ ПРОЕКТЫ WB И OZON</p><h1 id="calendar-title">{data?.canManage?'Календарь команды':'Мой график'}</h1><p>{data?.canScheduleForOthers?'Назначайте даты и время задач в календаре выбранного специалиста.':data?.canManage?'Распределите задачи по дням. Время оценит назначенный специалист.':'Перетащите задачу в свободное место календаря и выберите длительность.'}</p></div><a className="btn" href="/?screen=guide#guide-calendar"><CalendarDays size={16}/>Как планировать</a></header>
    {entry.period&&focusTask?<aside className="lc-plan-focus"><div><strong>План «{focusTask.planTitle}» · {focusPerson?.name||focusTask.assignee}</strong><p>Разложите задачи нового плана по дням. В календаре видна и занятость по другим проектам.</p></div><button className="btn mini" onClick={()=>setFocusPeriod(v=>v?'':entry.period)}>{focusPeriod?'Показать задачи всех проектов':'Только задачи этого плана'}</button></aside>:null}
    <div className="lc-summary"><div><span>Без оценки времени</span><strong>{tasks.filter(t=>!t.closed&&needsEstimate(t)).length}<small> задач</small></strong></div><div><span>{view==='month'?'Оценено на месяц':view==='day'?'Оценено на день':'Оценено на неделю'}</span><strong>{duration(used)}</strong></div><div><span>{view==='month'?'Задач в этом месяце':view==='day'?'Задач на этот день':'Задач на этой неделе'}</span><strong>{scheduled.length}</strong></div><div><span>Рабочий день</span><strong>8 часов<small> на специалиста</small></strong></div></div>
    <div className="lc-toolbar"><div className="lc-week-nav"><div className="lc-arrows"><button aria-label="Предыдущий период" onClick={()=>navigate(-1)}><ChevronLeft size={18}/></button><button aria-label="Следующий период" onClick={()=>navigate(1)}><ChevronRight size={18}/></button></div><label className="lc-date-picker"><CalendarDays size={18}/><strong>{view==='month'?date(selectedDay,{month:'long',year:'numeric'}):view==='day'?date(selectedDay,{day:'numeric',month:'long',year:'numeric'}):date(start,{day:'numeric',month:'short'})+' — '+date(shift(start,6),{day:'numeric',month:'short',year:'numeric'})}</strong><input type="date" aria-label="Выбрать дату календаря" value={selectedDay} onChange={e=>{if(e.target.value)changeWeek(e.target.value)}}/></label><button className="btn lc-today" onClick={()=>changeWeek(today())}>Сегодня</button></div>
      {data?.canManage?<label className="lc-person-picker"><Users size={17}/><select aria-label="Специалисты в календаре" value={assignee||data.assignee} onChange={e=>{setAssignee(e.target.value);setData(null);setPlacing(null);setFocusPeriod('')}}><option value="all">Все специалисты</option>{data.people.map(p=><option key={p.login} value={p.login}>{p.name}</option>)}</select></label>:null}
      <div className="lc-view-switch" aria-label="Вид календаря">{[['day','День'],['week','Неделя'],['month','Месяц']].map(([key,label])=><button key={key} className={view===key?'active':''} aria-pressed={view===key} onClick={()=>setView(key)}>{label}</button>)}</div>
    </div>
    {error?<div className="lc-error" role="alert">{error}<button className="btn mini" onClick={()=>setRefresh(n=>n+1)}>Обновить</button></div>:null}
    {loading&&!data?<p className="lc-empty" role="status">Загружаем задачи по всем проектам…</p>:null}
    {data?<>
      <section className="lc-backlog"><div className="lc-section-head"><div><h2>{data.canScheduleForOthers?'Задачи для планирования':data.canManage?'Распределить задачи по дням':'Нужно назначить время'} <span>{queue.length}</span></h2><p>{data.canScheduleForOthers?'Выберите день или свободную получасовую ячейку в календаре исполнителя.':data.canManage?'Назначьте день без указания часов — длительность оценит специалист.':'Перетащите задачу в получасовую ячейку. В окне нужно выбрать только длительность.'}</p></div><label className="lc-search"><Search size={17}/><input type="search" aria-label="Найти задачу или проект" placeholder="Задача или проект" value={query} onChange={e=>setQuery(e.target.value)}/></label></div>
        {queue.length?<div className="lc-backlog-grid">{queue.map(task=>{
          const canPlace=canPlaceTime(task,data),slot=pendingSlot(task);
          const canAssignDay=task.canEdit&&task.assignee!==data.login;
          const dayAction=slot?'Изменить день':'Назначить день';
          return <article className={'lc-queue-task '+(placing?.id===task.id?'is-placing':'')} key={task.id} draggable={task.canEdit} onDragStart={e=>startDrag(e,task,slot)}>
            {task.canEdit?<DragGrip task={task}/>:null}
            <div><Project task={task}/><h3>{task.title}</h3><p>{workLabel(task)?workLabel(task)+' · ':''}{data.people.find(p=>p.login===task.assignee)?.name||task.assignee} · {status[task.status]||'В работе'}</p>{slot?<p className="lc-pending-note">{task.schedule.filter(s=>s.plannedOnly).map(s=>date(s.day,{day:'numeric',month:'short'})).join(', ')} · нужно оценить</p>:null}</div>
            <div className="lc-task-actions">
              {canPlace?<button className="btn primary" onClick={()=>choosePlace(task,slot)}><Clock3 size={15}/>Выбрать место</button>:null}
              {canAssignDay?<button className={canPlace?'lc-open':'btn primary'} aria-label={dayAction} title={canPlace?dayAction:undefined} onClick={()=>assignDay(task)}><CalendarDays size={15}/>{canPlace?null:dayAction}</button>:null}
              <button className="lc-open" aria-label={'Открыть задачу: '+task.title} onClick={()=>open(task)}><ArrowUpRight size={18}/></button>
            </div>
          </article>;
        })}</div>:<div className="lc-empty">{query?'По этому запросу нет задач.':data.canManage&&!data.canScheduleForOthers?'Все задачи распределены по дням. Длительности специалист назначит в своём графике.':'Все текущие задачи оценены. Новые появятся здесь автоматически.'}</div>}
      </section>
      <div id="lc-calendar-grid" className="lc-section-head lc-calendar-head"><div><h2>{view==='month'?'План на месяц':view==='day'?'План на день':'План на неделю'}</h2><p>По московскому времени · часы суммируются по всем проектам каждого специалиста.</p></div><span className="lc-legend"><i/>Назначенное время</span></div>
      {placing?<div className="lc-placing-banner">
        <span>Выберите свободную получасовую ячейку для задачи <strong>«{placing.title}»</strong>.
          {placing.periodStart?<> Период с {date(placing.periodStart,{day:'numeric',month:'long'})} по {date(placing.periodEnd,{day:'numeric',month:'long'})}.</>:null}
        </span>
        <button className="btn mini" onClick={()=>setPlacing(null)}>Отмена</button>
      </div>:null}
      <div className="lc-mobile-days" aria-label="Дни недели">{Array.from({length:7},(_,i)=>{const day=shift(start,i);return <button className={day===selectedDay?'active':''} key={day} onClick={()=>setSelectedDay(day)}><span>{date(day,{weekday:'short'})}</span><strong>{date(day,{day:'numeric'})}</strong></button>})}</div>
      {people.map(person=><CalendarGrid key={person.login} person={person} data={data} view={view} start={start} selectedDay={selectedDay} rangeStart={rangeStart} placementTask={placing?.assignee===person.login?placing:null} matches={matches} onOpen={open} onEdit={edit} onPlace={choosePlace} onDay={day=>{changeWeek(day);setView('day')}} onPick={(day,minute,end)=>pick(day,minute,end,person.login)}/>) }
      {!people.length?<p className="lc-empty">Пока нет назначенных специалистов. Назначьте команду в кабинете клиента.</p>:null}
      <p className="lc-footnote">Задачи без оценки показаны отдельно. Лимит — 8 часов по всем проектам специалиста.</p>
    </>:null}
    {picker?<div className="modal-backdrop"><section className="modal lc-schedule-modal" role="dialog" aria-modal="true" aria-label="Выбрать задачу"><div className="modal-head"><div><h2>Какую задачу запланировать?</h2><p>{date(picker.day,{day:'numeric',month:'long'})}{picker.startMinute!=null?' · '+clock(picker.startMinute):''}</p></div><button className="lc-open" aria-label="Закрыть" onClick={()=>setPicker(null)}><X size={18}/></button></div><div className="modal-body lc-pick-list">{tasks.filter(t=>t.assignee===picker.assignee&&t.canEdit&&!t.closed&&(canPlaceTime(t,data)||!t.schedule.some(s=>s.minutes!=null))).map(task=><button key={task.id} onClick={()=>{edit({task,day:picker.day,startMinute:picker.startMinute,windowEnd:picker.windowEnd,slot:pendingSlot(task)});setPicker(null)}}><Project task={task}/><strong>{task.title}</strong><span>{canPlaceTime(task,data)?'Выбрать длительность':'Назначить день'}</span></button>)}</div></section></div>:null}
    {editing?.kind==='day'?<DayDialog value={editing} apiRequest={apiRequest} onClose={()=>setEditing(null)} onSaved={saved}/>:null}
    {editing?.kind==='time'?<DurationDialog value={editing} apiRequest={apiRequest} onClose={()=>setEditing(null)} onSaved={saved}/>:null}
  </section>;
}
function Project({task}){return <span className="lc-project"><b className={task.marketplace==='Ozon'?'ozon':'wb'}>{task.marketplace==='Ozon'?'OZON':'WB'}</b><span>{task.project}</span></span>}

export function DayDialog({value,apiRequest,onClose,onSaved}){
  const {task,slot}=value,[day,setDay]=useState(value.day),[busy,setBusy]=useState(false),[error,setError]=useState(''),[suggestions,setSuggestions]=useState(null);
  const [load,setLoad]=useState(null),[loadError,setLoadError]=useState(false),[check,setCheck]=useState(0);
  useEffect(()=>{let active=true;setLoad(null);setLoadError(false);if(!day)return()=>{active=false};apiRequest(api+'/calendar?'+new URLSearchParams({start:day,end:day,assignee:task.assignee})).then(result=>{if(active)setLoad(result.days.find(d=>d.day===day&&d.assignee===task.assignee)||null)}).catch(()=>{if(active)setLoadError(true)});return()=>{active=false}},[task.id,task.assignee,day,check]);
  const full=load?.used>=480;
  async function save(target=day){setBusy(true);setError('');setSuggestions(null);try{await apiRequest(api,{method:'POST',body:JSON.stringify({portalId:task.portalId,action:'calendar_assign_day',taskId:task.id,day:target,assignmentId:slot?.plannedOnly?slot.id:undefined})});onSaved()}catch(e){setError(errorText(e.message));setSuggestions(e.payload?.suggestions)}finally{setBusy(false)}}
  async function remove(){setBusy(true);try{await apiRequest(api,{method:'POST',body:JSON.stringify({portalId:task.portalId,action:'calendar_unassign_day',taskId:task.id,assignmentId:slot.id})});onSaved()}catch(e){setError(errorText(e.message))}finally{setBusy(false)}}
  return <div className="modal-backdrop"><form className="modal lc-schedule-modal" role="dialog" aria-modal="true" aria-labelledby="lc-day-title" onSubmit={e=>{e.preventDefault();save()}}><div className="modal-head"><div><h2 id="lc-day-title">{slot?'Изменить день':'Назначить день'}</h2><Project task={task}/></div><button className="lc-open" type="button" aria-label="Закрыть" onClick={onClose} disabled={busy}><X size={20}/></button></div><div className="modal-body"><h3>{task.title}</h3><label className="field-label">День выполнения<input type="date" required value={day} min={task.periodStart||undefined} max={task.periodEnd||undefined} onChange={e=>{setDay(e.target.value);setError('');setSuggestions(null)}}/></label><div className="lc-day-load" aria-live="polite">{load?<><p>Занято по всем проектам: <strong>{duration(load.used)} из 8 ч</strong>. Свободно {duration(Math.max(0,480-load.used))}.</p>{load.unestimated?<p>Ещё {load.unestimated} задач без оценки длительности.</p>:null}{full?<p className="form-error" role="alert">День уже заполнен задачами. Выберите другую дату.</p>:null}{load.tasks.filter(t=>t.id!==task.id).map(t=><p key={t.slotId||t.id}>{t.project} · {t.title} · {t.plannedOnly?'нужно оценить':duration(t.minutes)}</p>)}</>:loadError?<p role="alert">Не удалось проверить занятость. <button className="btn mini" type="button" onClick={()=>setCheck(n=>n+1)}>Повторить проверку</button></p>:<p>Проверяем занятость по всем проектам…</p>}</div><p className="lc-footnote">Начало и длительность назначит технический специалист. Задача появится в его плане с пометкой «Нужно оценить».</p>{error?<p className="form-error" role="alert">{error}</p>:null}{suggestions?.length?<div className="lc-overload"><p>Дни с доступным рабочим временем:</p>{suggestions.map(s=><button className="btn" type="button" disabled={busy} key={s.day} onClick={()=>save(s.day)}>{date(s.day,{day:'numeric',month:'long'})} · оценено {duration(s.used)} из 8 ч</button>)}</div>:null}</div><div className="modal-actions">{slot?.plannedOnly?<button className="btn ghost" type="button" onClick={remove} disabled={busy}>Снять день</button>:null}<button className="btn" type="button" onClick={onClose} disabled={busy}>Отмена</button><button className="btn primary" disabled={busy}>{busy?'Сохраняем…':'Назначить на день'}</button></div></form></div>;
}

function DurationDialog({value,apiRequest,onClose,onSaved}){
  const {task,slot,assigneeName}=value,day=value.day,startMinute=value.startMinute??slot?.startMinute,startTime=clock(startMinute),windowEnd=value.windowEnd??Math.max(1080,(slot?.startMinute||0)+(slot?.minutes||0));
  const [window,setWindow]=useState(null),[minutes,setMinutes]=useState(null),[busy,setBusy]=useState(false),[error,setError]=useState('');
  useEffect(()=>{let active=true;apiRequest(api+'/calendar-window?'+new URLSearchParams({portal_id:task.portalId,taskId:task.id,day,startTime,windowEnd})).then(result=>{if(active){setWindow(result);const choices=durationChoices(result.maxMinutes);setMinutes(choices.includes(slot?.minutes)?slot.minutes:choices.includes(60)?60:choices[0]??null)}}).catch(e=>{if(active)setError(errorText(e.message))});return()=>{active=false}},[task.id,day,startTime,windowEnd]);
  async function save(){setBusy(true);setError('');try{await apiRequest(api,{method:'POST',body:JSON.stringify({portalId:task.portalId,action:'calendar_schedule',taskId:task.id,day,startTime,windowEnd,minutes:Number(minutes),moveFrom:slot?.day})});onSaved()}catch(e){setError(errorText(e.message))}finally{setBusy(false)}}
  async function remove(){setBusy(true);try{await apiRequest(api,{method:'POST',body:JSON.stringify({portalId:task.portalId,action:'calendar_unschedule',taskId:task.id,scheduleId:slot.id})});onSaved()}catch(e){setError(errorText(e.message))}finally{setBusy(false)}}
  const choices=durationChoices(window?.maxMinutes||0),estimated=slot&&!slot.plannedOnly&&slot.minutes!=null;
  return <div className="modal-backdrop"><form className="modal lc-schedule-modal" role="dialog" aria-modal="true" aria-labelledby="lc-duration-title" onSubmit={e=>{e.preventDefault();save()}}><div className="modal-head"><div><h2 id="lc-duration-title">Сколько времени займёт задача?</h2><Project task={task}/></div><button className="lc-open" type="button" aria-label="Закрыть" onClick={onClose} disabled={busy}><X size={20}/></button></div><div className="modal-body"><h3>{task.title}</h3>
    {assigneeName?<p className="lc-footnote">Исполнитель — {assigneeName}</p>:null}
    <div className="lc-slot-readonly"><CalendarDays size={18}/><div><strong>{date(day,{weekday:'long',day:'numeric',month:'long'})}</strong><p>Начало {startTime} МСК · {window?'свободно '+duration(window.maxMinutes):'проверяем свободное окно…'}</p></div></div>{choices.length?<><label className="field-label">Длительность<select required value={minutes??''} onChange={e=>setMinutes(Number(e.target.value))}>{choices.map(n=><option key={n} value={n}>{duration(n)}</option>)}</select></label>{choices.length===1?<p className="lc-footnote">В этом окне помещается только {duration(choices[0])}. Для большей длительности выберите другое место в календаре.</p>:<div className="lc-presets">{choices.filter(n=>[30,60,90,120,240,480].includes(n)).map(n=><button className={Number(minutes)===n?'active':''} type="button" key={n} onClick={()=>setMinutes(n)}>{duration(n)}</button>)}</div>}</>:window?<p className="form-error" role="alert">Это место уже занято или дневной лимит исчерпан. Перетащите задачу в другое свободное окно.</p>:null}<p className="lc-footnote">Дата и начало взяты из ячейки календаря. Чтобы изменить их, перетащите задачу в другое место.</p>{error?<p className="form-error" role="alert">{error}</p>:null}</div><div className="modal-actions">{estimated?<button className="btn ghost" type="button" disabled={busy} onClick={remove}>Убрать время</button>:null}<button className="btn" type="button" onClick={onClose} disabled={busy}>Отмена</button><button className="btn primary" disabled={busy||!minutes||!window||!!error}>{busy?'Сохраняем…':'Запланировать'}</button></div></form></div>;
}
function durationChoices(maximum){if(maximum<=0)return [];if(maximum<30)return [maximum];return Array.from({length:Math.floor(maximum/30)},(_,i)=>(i+1)*30)}

function CalendarGrid({person,data,view,start,selectedDay,rangeStart,placementTask,matches,onOpen,onEdit,onPlace,onDay,onPick}){
  const days=Array.from({length:view==='month'?42:view==='day'?1:7},(_,i)=>view==='month'?shift(rangeStart,i):view==='day'?selectedDay:shift(start,i));
  const values=day=>data.days.find(d=>d.day===day&&d.assignee===person.login);
  const timed=data.days.filter(d=>d.assignee===person.login&&days.includes(d.day)).flatMap(d=>d.tasks).filter(t=>t.startMinute!=null);
  const firstHour=Math.min(9,...timed.map(t=>Math.floor(t.startMinute/60))),lastHour=Math.max(18,...timed.map(t=>Math.ceil((t.startMinute+t.minutes)/60)));
  const hours=Array.from({length:lastHour-firstHour},(_,i)=>firstHour+i),cells=Array.from({length:(lastHour-firstHour)*2},(_,i)=>firstHour*60+i*30);
  const color=task=>{let n=0;for(const c of task.project)n=(n+c.charCodeAt(0))%4;return 'lc-color-'+n};
  const event=(task,day,positioned=false)=>{
    const slot={id:task.slotId,day,minutes:task.minutes,startMinute:task.startMinute,plannedOnly:task.plannedOnly};
    const canPlace=canPlaceTime(task,data),canMove=task.canEdit&&(canPlace||task.plannedOnly);
    return <article className={'lc-event '+color(task)+(positioned?' lc-timed-event':'')+(task.plannedOnly?' lc-unestimated-event':'')} key={task.id} style={positioned?{top:(task.startMinute-firstHour*60)+'px',height:Math.max(25,task.minutes)+'px'}:undefined} draggable={canMove} onDragStart={e=>startDrag(e,task,slot)}>{canMove?<DragGrip task={task}/>:null}<button className="lc-event-main" onClick={()=>onOpen(task)}><span>{task.plannedOnly?'Нужно оценить':task.startMinute!=null?clock(task.startMinute)+' — '+clock(task.startMinute+task.minutes):duration(task.minutes)}</span><strong>{task.title}</strong><small>{task.marketplace==='Ozon'?'OZON':'WB'} · {task.project}{workLabel(task)?' · '+workLabel(task):''}</small></button>{canMove?<button className="lc-event-edit" aria-label={(task.plannedOnly?(canPlace?'Разместить задачу: ':'Изменить день: '):'Изменить длительность: ')+task.title} onClick={()=>canPlace&&task.plannedOnly?onPlace(task,slot):onEdit({task,day,slot,windowEnd:lastHour*60})}>{task.plannedOnly&&!canPlace?<CalendarDays size={12}/>:<Clock3 size={12}/>}</button>:null}</article>;
  };
  function drop(e,day,minute){
    e.preventDefault();
    let item;
    try{item=JSON.parse(e.dataTransfer.getData('text/opticards-task'))}catch{return}
    const task=data.tasks.find(t=>t.id===item.id&&t.assignee===person.login&&t.canEdit);
    if(!task||(!canPlaceTime(task,data)&&item.slot&&!item.slot.plannedOnly))return;
    const dayOnly=task.assignee!==data.login&&minute==null&&(!item.slot||item.slot.plannedOnly);
    onEdit({task,day,startMinute:minute,windowEnd:lastHour*60,slot:item.slot,kind:dayOnly?'day':undefined});
  }
  return <section className="lc-person-week" aria-label={'График: '+person.name}><div className="lc-person-head"><span className="lc-avatar">{initials(person.name)}</span><div><h3>{person.name}</h3><p>{duration(data.days.filter(d=>d.assignee===person.login&&days.includes(d.day)).reduce((n,d)=>n+d.used,0))} {view==='month'?'за видимый период':view==='day'?'на день':'на неделю'}</p></div></div>
    {view==='month'?<div className="lc-month">{Array.from({length:7},(_,i)=><div className="lc-month-weekday" key={i}>{date(shift(start,i),{weekday:'short'})}</div>)}{days.map(day=>{const d=values(day);return <div key={day} className={'lc-month-day '+(day.slice(0,7)!==selectedDay.slice(0,7)?'is-outside ':'')+(day===today()?'is-today':'')} onDragOver={e=>e.preventDefault()} onDrop={e=>drop(e,day,null)}><button className="lc-month-date" onClick={()=>onDay(day)}>{date(day,{day:'numeric'})}</button>{d?.used?<span className="lc-month-load">{duration(d.used)}</span>:null}<div>{d?.tasks.filter(matches).map(t=>event(t,day))}</div></div>})}</div>:<div className={'lc-time-calendar '+(view==='day'?'lc-single-day':'')} style={{'--lc-days':view==='day'?1:7}}><div className="lc-time-head"><div className="lc-time-zone">МСК</div>{days.map(day=>{const d=values(day);return <div key={day} className={'lc-time-day-head '+(day===selectedDay?'is-selected ':'')+(day===today()?'is-today':'')}><button onClick={()=>onDay(day)}><span>{date(day,{weekday:'short'})}</span><strong>{date(day,{day:'numeric',month:'short'})}</strong></button><small>{duration(d?.used||0)} / 8 ч</small>{d?.unestimated?<span className="lc-pending-count">{d.unestimated} без оценки</span>:null}<progress aria-label={'Загрузка '+person.name+' '+day} value={d?.used||0} max="480"/></div>})}</div>
      {days.some(day=>values(day)?.tasks.some(t=>t.startMinute==null))?<div className="lc-no-start"><span>Без оценки / начала</span>{days.map(day=><div key={day} className={day===selectedDay?'is-selected':''} onDragOver={e=>e.preventDefault()} onDrop={e=>drop(e,day,null)}>{values(day)?.tasks.filter(t=>t.startMinute==null&&matches(t)).map(t=>event(t,day))}</div>)}</div>:null}
      <div className="lc-time-scroll"><div className="lc-time-body" style={{height:(lastHour-firstHour)*60}}><div className="lc-hours">{hours.map(hour=><span key={hour}>{clock(hour*60)}</span>)}</div>{days.map(day=><div key={day} className={'lc-time-column '+(day===selectedDay?'is-selected ':'')+(!person.weekdays.includes((new Date(day+'T12:00:00Z').getUTCDay()+6)%7)?'is-off':'')} onDragOver={e=>e.preventDefault()} onDrop={e=>{const rect=e.currentTarget.getBoundingClientRect();drop(e,day,Math.floor((e.clientY-rect.top)/30)*30+firstHour*60)}}>{cells.map(minute=><button className="lc-hour-slot" disabled={placementTask?!taskIncludesDay(placementTask,day):false} aria-label={'Разместить на '+day+' в '+clock(minute)} key={minute} style={{top:minute-firstHour*60,height:30}} onClick={()=>onPick(day,minute,lastHour*60)}/>)}{values(day)?.tasks.filter(t=>t.startMinute!=null&&matches(t)).map(t=>event(t,day,true))}{(values(day)?.used||0)>(values(day)?.tasks.reduce((n,t)=>n+(t.minutes||0),0)||0)?<p className="lc-hidden">Другая занятость: {duration(values(day).used-values(day).tasks.reduce((n,t)=>n+(t.minutes||0),0))}</p>:null}</div>)}</div></div></div>}
  </section>;
}
