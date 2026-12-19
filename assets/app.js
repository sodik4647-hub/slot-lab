(() => {
  'use strict';
  const at=id=>document.getElementById(id);
  const vm={live:null,zones:[],rulesBase:null,ruleDirty:false,ruleConflict:'',editor:null,deletion:null,busy:'',
    report:null,reportController:null,reportEpoch:0,page:0,sequence:0,backupPending:false,
    picks:new Set(),retainedPicks:null,share:null,shareController:null,shareEpoch:0,
    diagnosis:null,diagnoseController:null,diagnoseEpoch:0,
    busyLocal:null,busyLocalController:null,busyLocalEpoch:0,busyLocalPicked:{start:null,end:null}};
  const DAYS=['Понедельник','Вторник','Среда','Четверг','Пятница','Суббота','Воскресенье'];
  const GROUPS=[['openings','Рабочее время'],['breaks','Перерывы']];
  const MIN_DATE='2000-01-01',MAX_DATE='2099-12-31',RANGE_LIMIT=14,PER_PAGE=20;
  const MAX_INTERVALS=8,MAX_EXCEPTIONS=366,MAX_BUSY=500;
  const REPORT_STATUS={available:'Есть подходящие окна',closed:'Закрыто',no_fit:'Нет окна нужной длины',
    dst_unavailable:'Недоступно из-за перевода часов'};
  const DIAGNOSIS={
    available:['Окно подходит','Начало входит в выбранную сетку, а окно помещается в рабочий интервал и не пересекается с перерывом или занятостью.'],
    closed:['День закрыт','На эту дату нет рабочих интервалов.'],
    dst_unavailable:['День пропущен из-за перевода часов','Граница рабочего времени или перерыва повторяется или не существует. Для этого дня окна не рассчитываются.'],
    outside_opening:['Начало вне рабочих часов','У выбранного начала нет рабочего интервала, в который оно входит.'],
    ends_after_opening:['Окно выходит за рабочие часы','Начало внутри рабочего интервала, но окно выбранной длительности не помещается до его конца.'],
    ambiguous_start:['Начало повторяется при переводе часов','В этот день выбранное местное время начала соответствует двум разным моментам. Оно не предлагается.'],
    nonexistent_start:['Начало отсутствует при переводе часов','В этот день местные часы пропускают выбранное время начала.'],
    ambiguous_end:['Конец повторяется при переводе часов','В этот день местное время окончания соответствует двум разным моментам.'],
    nonexistent_end:['Конец отсутствует при переводе часов','В этот день местные часы пропускают время окончания выбранного окна.'],
    elapsed_mismatch:['Реальная длительность отличается','Из-за перевода часов между началом и концом проходит другое число минут.'],
    off_grid:['Начало не совпадает с шагом','Время не попадает в сетку предложений. Шаг отсчитывается от начала соответствующего рабочего интервала.'],
    break:['Окно пересекает перерыв','Часть выбранного времени занята перерывом рабочего расписания.'],
    busy:['Окно пересекает занятость','Часть выбранного времени уже недоступна. Данные занятых интервалов здесь не показываются.'],
  };
  const digest=value=>JSON.stringify(value);
  const copy=value=>JSON.parse(JSON.stringify(value));
  const val=id=>at(id)?.value??'';
  const natural=(raw,min,max)=>/^\d{1,4}$/.test(raw)&&Number(raw)>=min&&Number(raw)<=max?Number(raw):null;
  const dayPattern=/^\d{4}-\d{2}-\d{2}$/;
  const actualDay=value=>dayPattern.test(value)&&!value.startsWith('0000-')&&Number.isFinite(Date.parse(value))&&
    new Date(`${value}T12:00:00Z`).toISOString().slice(0,10)===value;
  const validDay=value=>value>=MIN_DATE&&value<=MAX_DATE&&actualDay(value);
  const rangeDays=(from,to)=>Math.round((Date.parse(to)-Date.parse(from))/86_400_000)+1;
  const WALL=/^(?:0\d|1\d|2[0-3]):[0-5]\d$/;
  const keyOfBusy=entry=>`${entry.start}\x1f${entry.end}`;
  const by=(path,kind,fn)=>at(path)?.addEventListener(kind,fn);

  function create(tag,classes='',content){
    const node=document.createElement(tag);if(classes)node.className=classes;
    if(content!==undefined)node.textContent=String(content);return node;
  }
  function action(classes,label){const node=create('button',classes,label);node.type='button';return node;}
  function announce(target,content='',state=''){
    const node=typeof target==='string'?at(target):target;if(!node)return;
    if(node.textContent!==content)node.textContent=content;
    if(node.dataset.state!==state)node.dataset.state=state;
  }
  function hidden(id,hide){if(at(id))at(id).hidden=hide;}
  function allow(id,yes){if(at(id))at(id).disabled=!yes;}
  function focus(node,fallback){
    const target=node?.isConnected&&!node.disabled&&!node.hidden?node:at(fallback);
    target?.focus({preventScroll:true});
  }
  function echoDate(id){const value=val(id);announce(`${id}-note`,validDay(value)?`Выбрано: ${value}`:'');}
  function start(kind){vm.busy=kind;update();}
  function end(kind){if(vm.busy===kind)vm.busy='';update();}
  class RequestError extends Error{
    constructor(status,data){super(data?.message||data?.error||`Ответ локального сервера: ${status}.`);
      this.status=status;this.type=data?.code||data?.error;}
  }
  const errorText=error=>error instanceof RequestError?error.message:'Локальный сервер недоступен. Проверьте запуск и повторите действие.';
  async function send(path,method='GET',body,signal,accept='application/json'){
    const options={method,signal,cache:'no-store',credentials:'same-origin',redirect:'error',headers:{Accept:accept}};
    if(body!==undefined){options.headers['Content-Type']='application/json';options.body=JSON.stringify(body);}
    const response=await fetch(path,options);
    if(!response.ok)throw new RequestError(response.status,await response.json().catch(()=>({})));
    return response;
  }
  async function getJSON(path,method='GET',body,signal){
    const response=await send(path,method,body,signal);
    if(!/^application\/json(?:;|$)/i.test(response.headers.get('Content-Type')||''))throw new Error('Expected local JSON');
    return response.json();
  }
  function shape(raw){
    const state=raw?.state||raw;
    if(!Number.isInteger(state?.revision)||typeof state.zone!=='string'||!state.weekly||
       !Array.isArray(state.exceptions)||!Array.isArray(state.busy)||
       !DAYS.every((_,i)=>GROUPS.every(([key])=>Array.isArray(state.weekly[String(i+1)]?.[key]))))throw new Error('Invalid local workspace');
    return state;
  }
  function availableZoneOptions(selected){
    const select=at('workspace-zone');if(!select)return;
    const zones=[...new Set(vm.zones.length?vm.zones:[selected||'UTC'])];
    if(selected&&!zones.includes(selected))zones.unshift(selected);
    select.replaceChildren(...zones.map(zone=>new Option(zone,zone)));
    select.value=selected||zones[0]||'';
  }
  function rulesOf(state){return {zone:state.zone,weekly:copy(state.weekly)};}
  function makeInterval(transition={}){
    const row=create('div','rule-interval');
    for(const [key,label,placeholder] of [['start','Начало','09:00'],['end','Конец','17:00']]){
      const wrap=create('label','field interval-field');const input=create('input',`interval-${key}`);
      input.id=`slot-interval-${++vm.sequence}`;input.type='text';input.inputMode='text';input.maxLength=5;
      input.placeholder=placeholder;input.autocomplete='off';input.value=transition[key]??'';
      wrap.htmlFor=input.id;wrap.append(create('span','interval-label',label),input);row.append(wrap);
    }
    const remove=action('button quiet interval-remove','Убрать');
    remove.setAttribute('aria-label','Убрать интервал');row.append(remove);return row;
  }
  function listIntervals(scope){
    return Array.from(scope?.querySelectorAll('.rule-interval')||[]).map(row=>({
      start:row.querySelector('.interval-start').value,end:row.querySelector('.interval-end').value
    }));
  }
  function displayWeekly(values){
    availableZoneOptions(values.zone);
    const grid=at('weekly-grid');if(!grid)return;
    grid.replaceChildren(...DAYS.map((day,index)=>{
      const number=String(index+1),card=create('section','weekday-card');card.dataset.day=number;
      const header=create('header','weekday-heading');header.append(create('h3','weekday-title',day));card.append(header);
      for(const [kind,name] of GROUPS){
        const block=create('div','weekday-group');block.dataset.kind=kind;
        const toolbar=create('header','weekday-group-head');toolbar.append(create('h4','weekday-group-name',name));
        const plus=action('button quiet weekday-add',kind==='openings'?'Добавить часы':'Добавить перерыв');
        plus.dataset.kind=kind;plus.setAttribute('aria-label',`${plus.textContent}: ${day}`);toolbar.append(plus);
        const rows=create('div','weekday-intervals');rows.dataset.kind=kind;
        rows.append(...(values.weekly[number]?.[kind]||[]).map(makeInterval));block.append(toolbar,rows);card.append(block);
      }
      return card;
    }));
  }
  function readRules(){
    const weekly={};
    for(const [base] of DAYS.entries()){
      const day=String(base+1),card=at('weekly-grid')?.querySelector(`.weekday-card[data-day="${day}"]`);
      weekly[day]=Object.fromEntries(GROUPS.map(([key])=>[key,listIntervals(card?.querySelector(`.weekday-intervals[data-kind="${key}"]`))]));
    }
    return {zone:val('workspace-zone'),weekly};
  }
  function confirmIntervals(list,what,trim=true){
    if(list.length>MAX_INTERVALS)throw new Error(`${what}: слишком много интервалов.`);
    const result=list.map(({start,end})=>({start:trim?start.trim():start,end:trim?end.trim():end}));
    for(const row of result){
      if(!WALL.test(row.start)||(!WALL.test(row.end)&&row.end!=='24:00'))throw new Error(`${what}: введите ЧЧ:ММ; 24:00 допустимо только в конце.`);
      if(row.start>=row.end)throw new Error(`${what}: конец должен быть позже начала.`);
    }
    const sorted=result.slice().sort((a,b)=>a.start.localeCompare(b.start));
    if(sorted.some((row,index)=>index>0&&row.start<sorted[index-1].end))throw new Error(`${what}: интервалы пересекаются.`);
    return sorted;
  }
  function validatedRules(){
    const draft=readRules();
    if(!draft.zone||!vm.zones.concat(vm.live.zone).includes(draft.zone))throw new Error('Выберите часовой пояс из списка.');
    for(const [day,ranges] of Object.entries(draft.weekly)){
      for(const [kind,label] of GROUPS)ranges[kind]=confirmIntervals(ranges[kind],`${DAYS[Number(day)-1]}: ${label.toLowerCase()}`);
      if(!ranges.openings.length&&ranges.breaks.length)throw new Error(`${DAYS[Number(day)-1]}: в закрытый день перерывы не нужны.`);
    }
    return draft;
  }
  function setRecoveredRules(incoming,force=false){
    const next=rulesOf(incoming);
    if(!vm.rulesBase||force||!vm.ruleDirty){
      vm.rulesBase=next;vm.ruleDirty=false;vm.ruleConflict='';displayWeekly(next);return;
    }
    if(digest(next)===digest(vm.rulesBase))return;
    const base=vm.rulesBase,local=readRules(),changed=[];
    const blended={zone:local.zone===base.zone?next.zone:local.zone,weekly:{}};
    if(local.zone!==base.zone&&next.zone!==base.zone&&next.zone!==local.zone)changed.push('часовой пояс');
    for(const [key] of Object.entries(next.weekly)){
      const label=DAYS[Number(key)-1];blended.weekly[key]={};
      for(const [kind,type] of GROUPS){
        const have=digest(local.weekly[key][kind]),before=digest(base.weekly[key][kind]),now=digest(next.weekly[key][kind]);
        blended.weekly[key][kind]=have===before?next.weekly[key][kind]:local.weekly[key][kind];
        if(have!==before&&now!==before&&now!==have)changed.push(`${label} (${type.toLowerCase()})`);
      }
    }
    vm.rulesBase=next;displayWeekly(blended);vm.ruleDirty=digest(blended)!==digest(next);
    vm.ruleConflict=changed.length?`В другом окне изменено: ${changed.join(', ')}. Ваши значения сохранены и могут заменить их при повторном сохранении.`:'';
    announce('weekly-feedback',`${vm.ruleConflict||'Неизменённые поля подставлены из актуальных правил.'} Проверьте черновик перед сохранением.`,vm.ruleConflict?'error':'success');
  }
  function ruleEdited(){
    if(!vm.rulesBase)return;
    const dirty=digest(readRules())!==digest(vm.rulesBase);
    if(vm.report||vm.reportController)dropReport('Правила меняются. Сохраните их и подберите окна заново.','error');
    else announce('preview-feedback',dirty?'Сохраните рабочую неделю или отмените правки перед подбором.':'',dirty?'busy':'');
    if(vm.diagnosis||vm.diagnoseController)dropDiagnosis('Правила меняются. Сохраните их и проверьте начало заново.','error');
    if(vm.busyLocal||vm.busyLocalController)dropBusyLocal('Правила меняются. Проверьте местные часы снова.','error');
    else announce('diagnose-feedback',dirty?'Сохраните рабочую неделю или отмените правки перед проверкой.':'',dirty?'busy':'');
    vm.ruleDirty=dirty;
    announce('weekly-feedback',dirty?(vm.ruleConflict||'Есть несохранённые часы или часовой пояс.'):'',dirty?'busy':'');
    update();
  }
  function discardRules(){
    if(vm.busy||!vm.live)return;
    setRecoveredRules(vm.live,true);announce('weekly-feedback','Показаны сохранённые правила.','success');
    announce('preview-feedback','Можно подобрать окна по сохранённой неделе.','success');
    announce('diagnose-feedback','Можно проверить начало по сохранённой неделе.','success');update();
  }
  function displayInterval({start,end}){return `${start}–${end}`;}
  function describeException(record){
    const main=record?.openings||[];
    if(!main.length)return 'Закрыто на весь день';
    const breaks=record.breaks?.length?` · перерывы: ${record.breaks.map(displayInterval).join(', ')}`:'';
    return `Часы: ${main.map(displayInterval).join(', ')}${breaks}`;
  }
  function exceptionRecord(date){return vm.live?.exceptions.find(record=>record.date===date);}
  function busyRecord(key){return vm.live?.busy.find(record=>keyOfBusy(record)===key);}
  function displayExceptions(){
    const state=vm.live;if(!state)return;
    const host=at('exceptions-list');
    if(host)host.replaceChildren(...state.exceptions.map(record=>{
      const item=create('li','exception-entry');item.dataset.date=record.date;
      const main=create('div','entry-copy');main.append(create('strong','entry-title',record.date),create('span','entry-meta',describeException(record)));
      const edit=action('button quiet entry-action','Изменить');edit.dataset.exceptionDate=record.date;
      edit.setAttribute('aria-label',`Изменить исключение на ${record.date}`);item.append(main,edit);return item;
    }));
    hidden('exceptions-empty',state.exceptions.length>0);
  }
  function displayBusy(){
    const state=vm.live;if(!state)return;
    const host=at('busy-list');
    if(host)host.replaceChildren(...state.busy.map(record=>{
      const item=create('li','busy-entry');const key=keyOfBusy(record);
      const main=create('div','entry-copy');main.append(create('strong','entry-title',record.start),create('span','entry-meta',`До ${record.end} · UTC`));
      const edit=action('button quiet entry-action','Изменить');edit.dataset.busyKey=key;
      edit.setAttribute('aria-label',`Изменить занятость с ${record.start} до ${record.end}`);item.append(main,edit);return item;
    }));
    hidden('busy-empty',state.busy.length>0);
  }
  function applyWorkspace(source,{forceRules=false,allowOlder=false}={}){
    const data=shape(source);
    if(vm.live&&data.revision<vm.live.revision&&!allowOlder)return false;
    const changed=vm.live?.revision!==data.revision;
    vm.live=data;
    announce('preview-zone-note',`Часовой пояс подбора: ${data.zone}`);hidden('preview-zone-note',false);
    announce('diagnose-zone-note',`Часовой пояс проверки: ${data.zone}`);hidden('diagnose-zone-note',false);
    announce('busy-local-zone',`Сохранённый пояс: ${data.zone}`);
    if(changed&&(vm.report||vm.reportController||vm.shareController)){
      rememberAvailablePicks();
      dropReport('Правила изменились. Подберите окна заново для актуальной версии.','error',true);
    }
    updateComparisonZones();
    if(changed&&(vm.diagnosis||vm.diagnoseController))dropDiagnosis('Правила изменились. Проверьте начало заново.','error');
    if(changed&&(vm.busyLocal||vm.busyLocalController))dropBusyLocal('Правила изменились. Проверку местного времени нужно повторить.','error');
    setRecoveredRules(data,forceRules);
    displayExceptions();displayBusy();update();return true;
  }
  async function fetchWorkspace({allowOlder=false}={}){
    const before=vm.live?.revision;
    const state=await getJSON('/api/state');
    applyWorkspace(state,{allowOlder:allowOlder&&vm.live?.revision===before});
    return vm.live;
  }
  async function reloadWorkspace(){
    if(vm.busy)return;
    start('load');announce('status-bar','Читаем правила локального планировщика…','busy');
    const [state,zones]=await Promise.allSettled([getJSON('/api/state'),getJSON('/api/zones')]);
    try{
      if(state.status!=='fulfilled')throw state.reason;
      if(zones.status==='fulfilled'&&Array.isArray(zones.value.zones)){
        vm.zones=zones.value.zones.filter(zone=>typeof zone==='string'&&zone.length>0);
        if(vm.live)availableZoneOptions(val('workspace-zone')||vm.live.zone);
      }
      applyWorkspace(state.value,{allowOlder:true});
      announce('status-bar',`Рабочая область открыта. Ревизия ${vm.live.revision}.`+(zones.status==='rejected'?' Остались доступные ранее пояса.':''),'success');
    }catch(error){announce('status-bar',errorText(error),'error');}
    finally{end('load');}
  }
  function workspacePayload(changes={}){
    const {revision,zone,weekly,exceptions,busy}=vm.live;
    return {...{revision,zone,weekly,exceptions,busy},...changes};
  }
  async function saveRules(event){
    event.preventDefault();
    if(vm.busy||!vm.live||!vm.ruleDirty)return;
    let next;
    try{next=validatedRules();}catch(error){announce('weekly-feedback',error.message,'error');return;}
    const triggered=event.submitter||document.activeElement,wasFocused=triggered===document.activeElement;
    start('weekly');announce('weekly-feedback','Сохраняем рабочую неделю…','busy');
    try{
      const data=await getJSON('/api/workspace','PUT',workspacePayload(next));
      applyWorkspace(data,{forceRules:true});
      announce('weekly-feedback','Правила и часовой пояс сохранены.','success');
      announce('preview-feedback','Правила сохранены. Можно начать новый подбор.','success');
      announce('diagnose-feedback','Правила сохранены. Можно проверить начало.','success');
      announce('status-bar',`Правила сохранены. Действующий пояс: ${vm.live.zone}.`,'success');
    }catch(error){
      if(error.status===409){
        try{await fetchWorkspace();}
        catch(_error){/* Keep local fields even without a refreshed workspace. */}
        announce('weekly-feedback',`${vm.ruleConflict||'Изменения не записаны. Черновик сохранён.'} Проверьте текущие правила и сохраните снова.`, 'error');
      }else announce('weekly-feedback',`${errorText(error)} Ввод сохранён.`, 'error');
    }finally{
      end('weekly');
      if(wasFocused&&document.activeElement===document.body)focus(vm.ruleDirty?at('weekly-save'):at('rules-heading'));
    }
  }
  function exceptionGroups(opens=[],breaks=[]){
    at('exception-segments')?.replaceChildren(...opens.map(makeInterval));
    at('exception-breaks')?.replaceChildren(...breaks.map(makeInterval));
  }
  function showExceptionFields(){
    const closed=Boolean(at('exception-closed')?.checked);
    hidden('exception-range-fields',closed);hidden('exception-segments',closed);hidden('exception-breaks',closed);
    for(const id of ['exception-segments','exception-breaks']){const group=at(id)?.closest('.interval-group');if(group)group.hidden=closed;}
    hidden('exception-add-segment',closed);hidden('exception-add-break',closed);
    echoDate('exception-date');update();
  }
  function openException(trigger,date=''){
    if(!vm.live||vm.busy||vm.editor||!at('exception-dialog'))return;
    const recorded=date?exceptionRecord(date):null;
    if(date&&!recorded)return;
    if(!date&&vm.live.exceptions.length>=MAX_EXCEPTIONS)return;
    const dialog=at('exception-dialog');if(dialog.open)return;
    vm.editor={kind:'exception',key:date,trigger,original:recorded?copy(recorded):null};
    at('exception-date').value=recorded?.date||'';
    at('exception-closed').checked=Boolean(recorded&&!recorded.openings.length);
    exceptionGroups(recorded?.openings??[{}],recorded?.breaks??[]);
    announce('exception-heading',date?'Изменить исключение':'Новое исключение');announce('exception-feedback');
    showExceptionFields();dialog.showModal();focus(date?at('exception-closed'):at('exception-date'),'exception-close');
  }
  function openBusy(trigger,key=''){
    if(!vm.live||vm.busy||vm.editor||!at('busy-dialog'))return;
    const recorded=key?busyRecord(key):null;
    if(key&&!recorded)return;
    if(!key&&vm.live.busy.length>=MAX_BUSY)return;
    const dialog=at('busy-dialog');if(dialog.open)return;
    vm.editor={kind:'busy',key,trigger,original:recorded?copy(recorded):null};
    at('busy-start').value=recorded?.start||'';at('busy-end').value=recorded?.end||'';
    resetBusyLocal(true);
    announce('busy-heading',key?'Изменить занятость':'Новая занятость');announce('busy-feedback');
    update();dialog.showModal();focus(at('busy-start'),'busy-close');
  }
  function closeEditor(kind,updated=false){
    const editor=vm.editor;
    if(!editor||editor.kind!==kind||vm.deletion)return;
    vm.editor=null;
    if(kind==='busy')resetBusyLocal(true);
    const dialog=at(`${kind}-dialog`);if(dialog?.open)dialog.close();
    if(vm.busy===kind)end(kind);else update();
    const actions=at(kind==='exception'?'exceptions-list':'busy-list')?.querySelectorAll('button.entry-action')||[];
    const same=Array.from(actions).find(control=>(kind==='exception'?control.dataset.exceptionDate:control.dataset.busyKey)===editor.key);
    focus(same||editor.trigger,`${kind}-open`);
    if(updated&&document.activeElement===document.body)focus(at(`${kind}-open`),'status-bar');
  }
  function exceptionDraft(editor){
    const date=val('exception-date');
    if(!validDay(date))throw new Error('Укажите календарную дату с 2000 по 2099 год.');
    if(editor.key&&editor.key!==date)throw new Error('Дата существующего исключения не меняется.');
    if(!editor.key&&exceptionRecord(date))throw new Error('Исключение на этот день уже есть. Откройте его на изменение.');
    const closed=at('exception-closed').checked;
    const openings=closed?[]:confirmIntervals(listIntervals(at('exception-segments')),'Часы исключения');
    if(!closed&&!openings.length)throw new Error('Добавьте часы или отметьте «Закрыто весь день».');
    const breaks=closed?[]:confirmIntervals(listIntervals(at('exception-breaks')),'Перерывы исключения');
    return {date,openings,breaks};
  }
  function awareTime(raw){
    const value=raw.trim().replace(/−/g,'-');
    const parts=/^(\d{4}-\d{2}-\d{2})T((?:0\d|1\d|2[0-3]):[0-5]\d)(?:Z|[+-](?:0\d|1\d|2[0-3]):[0-5]\d)$/.exec(value);
    if(!parts||!actualDay(parts[1])||!Number.isFinite(Date.parse(value)))throw new Error('Введите время с явным смещением: 2026-10-25T02:30+02:00 или 2026-10-25T00:30Z.');
    return value;
  }
  function busyDraft(){
    const start=awareTime(val('busy-start')),end=awareTime(val('busy-end'));
    if(Date.parse(start)>=Date.parse(end))throw new Error('Конец занятости должен быть позже начала по UTC.');
    return {start,end};
  }
  function ruleDraftNotice(){return vm.ruleDirty?' Несохранённые часы недели не применялись.':'';}
  function staleEditorDescription(editor){
    if(editor.kind==='exception'){
      const current=identForEditor(editor);
      return current?`Сейчас на ${current.date}: ${describeException(current)}.`:'Этого исключения больше нет.';
    }
    return identForEditor(editor)?'Исходный интервал ещё в журнале.':'Исходный интервал больше не найден.';
  }
  function identForEditor(editor){
    return editor?.key?(editor.kind==='exception'?exceptionRecord(editor.key):busyRecord(editor.key)):null;
  }
  async function saveEditor(event,kind){
    event.preventDefault();
    const editor=vm.editor;
    if(editor?.kind!==kind||vm.busy||!vm.live)return;
    const scope=`${kind}-feedback`;
    let draft,changes;
    try{
      const baseline=identForEditor(editor);
      if(editor.key&&!baseline)throw new Error('Исходное значение уже изменено или удалено. Закройте форму и выберите актуальную запись.');
      if(kind==='exception'){
        draft=exceptionDraft(editor);
        changes={exceptions:[...vm.live.exceptions.filter(row=>row.date!==draft.date),draft]};
      }else{
        draft=busyDraft();
        changes={busy:[...vm.live.busy.filter(row=>keyOfBusy(row)!==editor.key),draft]};
      }
    }catch(error){announce(scope,error.message,'error');return;}
    const triggered=event.submitter||document.activeElement,wasFocused=triggered===document.activeElement;
    if(kind==='busy'&&(vm.busyLocal||vm.busyLocalController))dropBusyLocal('Сохраняются уже введённые ISO-поля.','busy');
    start(kind);announce(scope,'Сохраняем локальное правило…','busy');
    try{
      const data=await getJSON('/api/workspace','PUT',workspacePayload(changes));
      applyWorkspace(data);closeEditor(kind,true);
      announce('status-bar',(kind==='exception'?'Исключение сохранено.':'Занятость сохранена.')+ruleDraftNotice(),'success');
    }catch(error){
      if(error.status===409){
        try{await fetchWorkspace();}catch(_error){/* Keep draft when reconnecting failed. */}
        announce(scope,`Данные обновились. ${editor.key?staleEditorDescription(editor)+' ':''}Ваш ввод сохранён; проверьте его и сохраните снова.`, 'error');
      }else announce(scope,`${errorText(error)} Ввод сохранён.`, 'error');
    }finally{
      end(kind);
      if(vm.editor===editor&&wasFocused&&[document.body,at(`${kind}-dialog`)].includes(document.activeElement))focus(at(`${kind}-save`));
    }
  }
  function describeDeletion(item,kind){
    return kind==='exception'?`Убрать исключение на ${item.date}? ${describeException(item)}. Для даты снова будут действовать часы обычной недели.`:
      `Убрать занятость с ${item.start} до ${item.end}? Другие занятые интервалы останутся.`;
  }
  function openDelete(trigger){
    const editor=vm.editor,dialog=at('delete-dialog');
    if(!editor?.key||!dialog||dialog.open||vm.busy)return;
    const item=identForEditor(editor);
    if(!item){announce(`${editor.kind}-feedback`,'Записи уже нет. Закройте форму.','error');return;}
    if(editor.kind==='busy'&&(vm.busyLocal||vm.busyLocalController))dropBusyLocal();
    vm.deletion={trigger,editor,valid:true};
    announce('delete-title',editor.kind==='exception'?'Удалить исключение?':'Удалить занятость?');
    announce('delete-summary',describeDeletion(item,editor.kind));announce('delete-feedback');
    update();dialog.showModal();focus(at('delete-cancel'));
  }
  function leaveDelete(success=false){
    const pending=vm.deletion;
    if(!pending)return;
    vm.deletion=null;
    if(at('delete-dialog')?.open)at('delete-dialog').close();
    if(vm.busy==='delete')end('delete');else update();
    if(success)closeEditor(pending.editor.kind,true);
    else focus(pending.trigger,`${pending.editor.kind}-close`);
  }
  async function commitDelete(event){
    event.preventDefault();
    const action=vm.deletion;
    if(!action?.valid||vm.busy||!vm.live)return;
    const {editor}=action;
    if(!identForEditor(editor))return;
    const change=editor.kind==='exception'?{exceptions:vm.live.exceptions.filter(row=>row.date!==editor.key)}:
      {busy:vm.live.busy.filter(row=>keyOfBusy(row)!==editor.key)};
    start('delete');announce('delete-feedback','Удаляем указанное локальное правило…','busy');
    try{
      applyWorkspace(await getJSON('/api/workspace','PUT',workspacePayload(change)));
      leaveDelete(true);
      announce('status-bar',(editor.kind==='exception'?'Исключение удалено.':'Занятость удалена.')+ruleDraftNotice(),'success');
    }catch(error){
      if(error.status===409){
        try{await fetchWorkspace();}catch(_error){/* Still require another deliberate action. */}
        const current=identForEditor(editor);action.valid=Boolean(current);
        if(current)announce('delete-summary',describeDeletion(current,editor.kind));
        announce('delete-feedback',current?'Данные обновились. Проверьте запись и подтвердите удаление снова.':'Этой записи уже нет. Закройте подтверждение.','error');
      }else announce('delete-feedback',errorText(error),'error');
    }finally{end('delete');}
  }
  function drawOffset(timestamp){
    const offset=/(Z|[+-]\d{2}:\d{2})$/.exec(timestamp)?.[1];
    return offset==='Z'?'UTC':offset?`UTC${offset}`:'';
  }
  function reportScope(){
    const fromDate=val('preview-from'),toDate=val('preview-to')||fromDate,
      durationMinutes=natural(val('preview-duration'),5,480),stepMinutes=natural(val('preview-step')||'15',5,120);
    if(!validDay(fromDate)||!validDay(toDate)||fromDate>toDate||rangeDays(fromDate,toDate)>RANGE_LIMIT||durationMinutes===null||stepMinutes===null)return null;
    return {fromDate,toDate,durationMinutes,stepMinutes};
  }
  function sameScope(a,b){
    return Boolean(a&&b&&a.fromDate===b.fromDate&&a.toDate===b.toDate&&a.durationMinutes===b.durationMinutes&&a.stepMinutes===b.stepMinutes);
  }
  function reportReady(){
    return vm.report&&vm.report.revision===vm.live?.revision&&sameScope(reportScope(),vm.report.data)&&!vm.ruleDirty;
  }
  function hideReport(preserveShortlistController=false){
    vm.report=null;vm.page=0;
    at('slot-list')?.replaceChildren();at('preview-days')?.replaceChildren();hidden('preview-result',true);
    if(preserveShortlistController)clearShareText();else resetShortlist();
  }
  function dropReport(message='',kind='',keepPicks=false){
    if(!keepPicks)vm.retainedPicks=null;
    vm.reportEpoch++;vm.reportController?.abort();vm.reportController=null;hideReport();
    announce('preview-feedback',message,kind);
  }
  function reportFieldsEdited(){
    const existed=Boolean(vm.report||vm.reportController);
    const message=vm.ruleDirty?'Сохраните рабочую неделю или отмените правки перед подбором.':
      existed?'Параметры изменились. Подберите окна заново для просмотра или CSV.':'';
    dropReport(message,vm.ruleDirty?'busy':'');
    echoDate('preview-from');echoDate('preview-to');update();
  }
  function showDayLine(day){
    const row=create('li','preview-day-entry');row.dataset.date=day.date;row.dataset.status=day.status;
    const qualifier=day.rule==='exception'?'Исключение':'Рабочая неделя';
    const skipped=day.skippedDst?` · исключено при переводе часов: ${day.skippedDst}`:'';
    const status=day.status==='available'?`${REPORT_STATUS[day.status]}: ${day.count}`:REPORT_STATUS[day.status]||'Нет данных';
    row.append(create('strong','preview-day-date',day.date),create('span','preview-day-status',`${qualifier} · ${status}${skipped}`));
    return row;
  }
  function showSlot(slot,days){
    const row=create('li','slot-entry');row.dataset.date=slot.date;
    const fromOffset=drawOffset(slot.start),toOffset=drawOffset(slot.end);
    row.append(create('strong','slot-time',`${slot.startTime}–${slot.endTime}`),
      create('span','slot-meta',`${slot.date} · ${fromOffset===toOffset?fromOffset:`${fromOffset} → ${toOffset}`}`),
      create('span','slot-reason',days.get(slot.date)==='exception'?'Из часов исключения':'Из часов рабочей недели'));
    if(at('shortlist-panel')&&vm.report.data.slots.length>=2){
      const picker=create('label','slot-choice');const check=create('input','slot-pick');
      check.type='checkbox';check.id=`slot-pick-${++vm.sequence}`;check.value=slotKey(slot);check.checked=vm.picks.has(check.value);
      check.setAttribute('aria-label',`Выбрать ${slot.date}, ${slot.startTime}–${slot.endTime}, ${fromOffset}${toOffset!==fromOffset?` — ${toOffset}`:''}`);
      picker.htmlFor=check.id;picker.append(check,create('span','slot-pick-copy','В список'));row.append(picker);
    }
    return row;
  }
  function renderReportPage(){
    if(!vm.report)return;
    const results=vm.report.data,slots=results.slots,pages=Math.max(1,Math.ceil(slots.length/PER_PAGE));
    vm.page=Math.min(vm.page,pages-1);
    const days=new Map(results.days.map(day=>[day.date,day.rule]));
    at('slot-list')?.replaceChildren(...slots.slice(vm.page*PER_PAGE,(vm.page+1)*PER_PAGE).map(slot=>showSlot(slot,days)));
    hidden('slot-empty',slots.length>0);
    hidden('slot-pagination',pages<=1);hidden('slot-prev',pages<=1);hidden('slot-next',pages<=1);hidden('slot-page',pages<=1);
    announce('slot-page',`Страница ${vm.page+1} из ${pages}`);
  }
  function renderReport(){
    const result=vm.report.data,range=result.fromDate===result.toDate?result.fromDate:`${result.fromDate} — ${result.toDate}`;
    const bounded=result.truncated?` Показано ${result.slots.length} из ${result.total}; CSV содержит тот же ограниченный набор.`:'';
    announce('preview-title','Возможные окна, не брони');
    announce('preview-summary',`${range} включительно · ${result.zone} · ${result.durationMinutes} мин · шаг ${result.stepMinutes} мин · окон: ${result.total}.${bounded}`);
    at('preview-days')?.replaceChildren(...result.days.map(showDayLine));
    hidden('preview-days-panel',!result.days.length);
    renderReportPage();hidden('preview-result',false);
  }
  function validReport(data,scope,revision){
    const report=data?.suggestions;
    return data?.revision===revision&&sameScope(report,scope)&&report.zone===vm.live.zone&&
      Array.isArray(report.slots)&&Array.isArray(report.days)&&Number.isSafeInteger(report.total)&&
      report.total>=report.slots.length&&report.slots.every(row=>
        validDay(row.date)&&typeof row.startTime==='string'&&typeof row.endTime==='string'&&drawOffset(row.start||'')&&drawOffset(row.end||''));
  }
  function ownReport(scope,epoch,controller){
    return !controller.signal.aborted&&vm.reportEpoch===epoch&&sameScope(reportScope(),scope)&&!vm.ruleDirty;
  }
  async function resolveReportStale(scope,epoch,controller,forCsv){
    rememberAvailablePicks();hideReport();announce('preview-feedback','Правила изменились. Читаем актуальную версию…','busy');
    let updateState;
    try{updateState=await getJSON('/api/state','GET',undefined,controller.signal);}catch(_error){/* Keep operator dates and values. */}
    if(!ownReport(scope,epoch,controller))return false;
    if(updateState){try{applyWorkspace(updateState);}catch(_error){/* Leave last valid workspace. */}}
    announce('preview-feedback',`Правила изменились. Даты и параметры сохранены; подберите окна заново.${forCsv?' Файл не скачан.':''}`,'error');
    return true;
  }
  function slotKey(slot){return digest([slot.start,slot.end]);}
  function pickList(){
    const slots=vm.report?.data.slots||[];
    return slots.filter(slot=>vm.picks.has(slotKey(slot)));
  }
  function selectedPairs(){return pickList().map(({start,end})=>({start,end}));}
  function comparisonZone(){return val('shortlist-comparison-zone')||null;}
  function updateComparisonZones(){
    const select=at('shortlist-comparison-zone');if(!select||!vm.live)return;
    const allowed=Array.from(new Set(vm.zones)).filter(zone=>zone!==vm.live.zone);
    const signature=digest(allowed);
    if(select.dataset.options!==signature){
      const previous=select.value;
      select.dataset.options=signature;
      select.replaceChildren(new Option('Без второго пояса',''),...allowed.map(zone=>new Option(zone,zone)));
      select.value=allowed.includes(previous)?previous:'';
    }
  }
  function rememberAvailablePicks(){
    if(comparisonZone()&&vm.report&&vm.picks.size&&sameScope(reportScope(),vm.report.data)){
      const {zone,fromDate,toDate,durationMinutes,stepMinutes}=vm.report.data;
      vm.retainedPicks={zone,scope:{fromDate,toDate,durationMinutes,stepMinutes},picks:[...vm.picks]};
    }
  }
  function restoreAvailablePicks(report){
    const remembered=vm.retainedPicks;vm.retainedPicks=null;
    if(!remembered||remembered.zone!==report.zone||!sameScope(remembered.scope,report))return;
    const available=new Set(report.slots.map(slotKey));
    for(const key of remembered.picks)if(available.has(key))vm.picks.add(key);
    const missing=remembered.picks.length-vm.picks.size;
    announce('shortlist-feedback',`Сохранено прежних отметок: ${vm.picks.size}${missing?`; больше недоступно: ${missing}`:''}. Подготовьте текст заново.`,vm.picks.size?'success':'error');
  }
  function clearShareText(){
    vm.share=null;
    if(at('shortlist-text'))at('shortlist-text').value='';
    at('shortlist-comparison-list')?.replaceChildren();hidden('shortlist-comparison',true);
    hidden('shortlist-output',true);
  }
  function resetShortlist(message='',state=''){
    vm.picks.clear();vm.shareEpoch++;vm.shareController?.abort();vm.shareController=null;
    clearShareText();announce('shortlist-feedback',message,state);
  }
  function cancelSharePreview(message='',state=''){
    vm.shareEpoch++;vm.shareController?.abort();vm.shareController=null;
    clearShareText();announce('shortlist-feedback',message,state);
  }
  function verifiedShortlist(){
    return Boolean(vm.share&&reportReady()&&vm.share.revision===vm.live.revision&&
      vm.share.selection===digest(selectedPairs())&&vm.share.comparison===comparisonZone());
  }
  function updateShortlist(){
    const size=vm.picks.size,canPick=Boolean(reportReady()&&!vm.busy),
      canVerify=canPick&&!vm.shareController&&size>=2&&size<=5;
    announce('shortlist-count',`Выбрано ${size} из 5.`);
    hidden('shortlist-panel',!vm.report||vm.report.data.slots.length<2);
    allow('shortlist-clear',canPick&&size>0);
    allow('shortlist-comparison-zone',canPick&&(at('shortlist-comparison-zone')?.options.length||0)>1);
    allow('shortlist-verify',canVerify);
    allow('shortlist-copy',canVerify&&verifiedShortlist());allow('shortlist-download',canVerify&&verifiedShortlist());
    for(const input of at('slot-list')?.querySelectorAll('input.slot-pick')||[]){
      input.checked=vm.picks.has(input.value);
      input.disabled=!canPick||(size>=5&&!input.checked);
    }
    at('shortlist-output')?.setAttribute('aria-busy',String(Boolean(vm.shareController)));
    const overview=at('shortlist-items');
    if(overview){
      const selected=pickList();
      const marker=digest(selected.map(slotKey));
      if(overview.dataset.selection!==marker){
        overview.dataset.selection=marker;
        overview.replaceChildren(...selected.map(slot=>create('li','shortlist-pick-summary',
          `${slot.date} · ${slot.startTime}–${slot.endTime} · ${drawOffset(slot.start)}`)));
      }
      overview.hidden=!selected.length;
    }
  }
  function shortlistChanged(event){
    const input=event.target.closest('input.slot-pick');
    if(!input||!reportReady()||vm.busy)return;
    if(input.checked){
      if(vm.picks.size>=5||!vm.report.data.slots.some(slot=>slotKey(slot)===input.value)){
        input.checked=false;return;
      }
      vm.picks.add(input.value);
    }else vm.picks.delete(input.value);
    cancelSharePreview(vm.picks.size>=2?'Выбор изменился. Проверьте текст перед копированием.':'');update();
  }
  function validShare(data,scope,revision,pairs,comparison){
    const result=data?.shortlist;
    if(data?.revision!==revision||!sameScope(result,scope)||result.zone!==vm.live.zone||result.count!==pairs.length||
       !Array.isArray(result.slots)||result.slots.length!==pairs.length||typeof result.text!=='string'||
       !result.text.endsWith('\n')||result.text.length>8192)return false;
    if(digest(result.slots.map(({start,end})=>({start,end})))!==digest(pairs))return false;
    if(!comparison)return !Object.hasOwn(result,'comparison');
    const compare=result.comparison;
    const stamp=/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?:Z|[+-]\d{2}:\d{2})$/;
    return compare?.zone===comparison&&Array.isArray(compare.slots)&&compare.slots.length===pairs.length&&
      compare.slots.every((row,index)=>row.sourceStart===pairs[index].start&&row.sourceEnd===pairs[index].end&&
        typeof row.start==='string'&&stamp.test(row.start)&&typeof row.end==='string'&&stamp.test(row.end));
  }
  function ownShare(scope,selection,revision,epoch,controller,comparison){
    return !controller.signal.aborted&&vm.shareEpoch===epoch&&reportReady()&&vm.live.revision===revision&&
      sameScope(reportScope(),scope)&&digest(selectedPairs())===selection&&comparisonZone()===comparison;
  }
  async function shareStale(scope,epoch,controller,mode,comparison){
    rememberAvailablePicks();hideReport(true);announce('shortlist-feedback','Правила изменились; обновляем рабочую область…','busy');
    announce('preview-feedback','Правила изменились. Старые окна скрыты.','busy');
    let state;
    try{state=await getJSON('/api/state','GET',undefined,controller.signal);}catch(_error){/* Leave previous authoritative workspace if offline. */}
    if(controller.signal.aborted||epoch!==vm.shareEpoch||!sameScope(reportScope(),scope)||comparisonZone()!==comparison)return false;
    if(state){try{applyWorkspace(state);}catch(_error){/* Leave most recent valid workspace. */}}
    resetShortlist();
    const result=mode==='download'?' Файл не скачан.':mode==='copy'?' Текст не скопирован.':'';
    const next=comparison?'Подберите окна заново; сохраним отметки, которые остались доступными.':'Подберите окна и выберите их заново.';
    announce('preview-feedback',`Правила изменились. ${next}${result}`,'error');
    return true;
  }
  function comparisonTime(value){
    const time=create('time','shortlist-zone-time',value.replace('T',' '));time.dateTime=value;return time;
  }
  function zoneBlock(role,zone,start,end){
    const block=create('div','shortlist-zone-block');
    const times=create('span','shortlist-zone-times');times.append(comparisonTime(start),document.createTextNode(' → '),comparisonTime(end));
    block.append(create('strong','shortlist-zone-name',`${role} · ${zone}`),times);return block;
  }
  function shareText(data,revision,selection,comparison){
    vm.share={revision,selection,comparison,text:data.text};
    if(at('shortlist-text'))at('shortlist-text').value=data.text;
    if(data.comparison){
      const rows=data.comparison.slots.map(entry=>{
        const row=create('li','shortlist-comparison-row'),pair=create('div','shortlist-zone-pair');
        pair.append(zoneBlock('Рабочий пояс',data.zone,entry.sourceStart,entry.sourceEnd),
          zoneBlock('Второй пояс',data.comparison.zone,entry.start,entry.end));
        row.append(pair);return row;
      });
      at('shortlist-comparison-list')?.replaceChildren(...rows);
    }
    hidden('shortlist-comparison',!data.comparison);hidden('shortlist-output',false);
  }
  function manualShare(){
    const field=at('shortlist-text');
    field?.focus();field?.select();
    announce('shortlist-feedback','Автокопирование недоступно. Текст выделен; скопируйте его вручную.','success');
  }
  async function runShortlist(event,mode){
    event.preventDefault();
    if(!reportReady()||vm.busy||vm.shareController)return;
    const scope=reportScope(),selected=selectedPairs(),comparison=comparisonZone();
    if(selected.length<2||selected.length>5||mode!=='verify'&&!verifiedShortlist())return;
    const revision=vm.live.revision,epoch=vm.shareEpoch,selection=digest(selected),controller=new AbortController();
    const lastVerified=vm.share?.text,trigger=event.currentTarget,focused=trigger===document.activeElement;
    vm.shareController=controller;
    announce('shortlist-feedback','Сверяем выбранные окна с текущими правилами…','busy');update();
    let success=false,stale=false,manual=false;
    try{
      const payload={revision,...scope,selected,...(comparison?{comparisonZone:comparison}:{})};
      if(mode==='download'){
        const response=await send('/api/shortlist','POST',{...payload,format:'text'},controller.signal,'text/plain');
        const file=await response.blob();const text=await file.text();
        if(!ownShare(scope,selection,revision,epoch,controller,comparison))return;
        if(!/^text\/plain(?:;|$)/i.test(response.headers.get('Content-Type')||'')||text!==lastVerified)throw new Error('Unconfirmed shortcode file');
        giveFile(file,'slot-lab-shortlist.txt');
        announce('shortlist-feedback','Текстовый файл скачивается. Ничего не отправлено.','success');
      }else{
        const data=await getJSON('/api/shortlist','POST',payload,controller.signal);
        if(!ownShare(scope,selection,revision,epoch,controller,comparison))return;
        if(!validShare(data,scope,revision,selected,comparison))throw new Error('Invalid local shortlist');
        shareText(data.shortlist,revision,selection,comparison);
        if(mode==='copy'){
          if(typeof navigator.clipboard?.writeText!=='function'){manualShare();manual=true;}
          else{
            start('clipboard');
            try{
              await navigator.clipboard.writeText(data.shortlist.text);
              if(ownShare(scope,selection,revision,epoch,controller,comparison))announce('shortlist-feedback','Проверенный текст скопирован. Ничего не отправлено.','success');
            }catch(_error){if(ownShare(scope,selection,revision,epoch,controller,comparison)){manualShare();manual=true;}}
            finally{end('clipboard');}
          }
        }else announce('shortlist-feedback','Текст проверен. Скопируйте или скачайте, если нужен список.','success');
      }
      success=true;
    }catch(error){
      if(!ownShare(scope,selection,revision,epoch,controller,comparison))return;
      if(error.status===409&&error.type==='stale')stale=await shareStale(scope,epoch,controller,mode,comparison);
      else announce('shortlist-feedback',errorText(error),'error');
    }finally{
      if(vm.shareController===controller)vm.shareController=null;
      update();
      if(!manual&&(success||stale||ownShare(scope,selection,revision,epoch,controller,comparison))&&focused&&
        sameScope(reportScope(),scope)&&(document.activeElement===trigger||document.activeElement===document.body)){
        if(stale)focus(at('preview-run'));
        else if(success&&mode==='verify')focus(at('shortlist-text'));
        else focus(trigger);
      }
    }
  }
  function diagnosisScope(){
    const date=val('diagnose-date'),startTime=val('diagnose-start').trim(),
      durationMinutes=natural(val('diagnose-duration'),5,480),stepMinutes=natural(val('diagnose-step')||'15',5,120);
    if(!validDay(date)||!WALL.test(startTime)||durationMinutes===null||stepMinutes===null)return null;
    return {date,startTime,durationMinutes,stepMinutes};
  }
  function sameDiagnosis(a,b){
    return Boolean(a&&b&&a.date===b.date&&a.startTime===b.startTime&&a.durationMinutes===b.durationMinutes&&a.stepMinutes===b.stepMinutes);
  }
  function hideDiagnosis(){
    vm.diagnosis=null;
    at('diagnose-options')?.replaceChildren();at('diagnose-details')?.replaceChildren();
    if(at('diagnose-result'))delete at('diagnose-result').dataset.status;
    hidden('diagnose-result',true);
  }
  function dropDiagnosis(message='',state=''){
    vm.diagnoseEpoch++;vm.diagnoseController?.abort();vm.diagnoseController=null;hideDiagnosis();
    announce('diagnose-feedback',message,state);
  }
  function editDiagnosis(){
    const active=Boolean(vm.diagnosis||vm.diagnoseController);
    const message=vm.ruleDirty?'Сохраните рабочую неделю или отмените правки перед проверкой.':active?'Ввод изменился. Проверьте это начало заново.':'';
    dropDiagnosis(message,vm.ruleDirty?'busy':'');echoDate('diagnose-date');update();
  }
  function resetDiagnosis(){
    at('diagnose-form')?.reset();dropDiagnosis('Поля очищены. Правила не менялись.','success');
    echoDate('diagnose-date');update();focus(at('diagnose-date'));
  }
  function updateDiagnosis(){
    const ready=Boolean(vm.live&&!vm.busy&&!vm.ruleDirty&&!vm.diagnoseController);
    allow('diagnose-run',ready&&Boolean(val('diagnose-date')&&val('diagnose-start')));
    allow('diagnose-clear',Boolean(val('diagnose-date')||val('diagnose-start')||vm.diagnosis||vm.diagnoseController));
    at('diagnose-result')?.setAttribute('aria-busy',String(Boolean(vm.diagnoseController)));
  }
  function validExample(slot,date){
    return slot?.date===date&&WALL.test(slot.startTime)&&((WALL.test(slot.endTime))||slot.endTime==='24:00')&&
      typeof slot.start==='string'&&typeof slot.end==='string'&&Boolean(drawOffset(slot.start)&&drawOffset(slot.end));
  }
  function diagnosisIsValid(data,scope,revision){
    const result=data?.diagnosis;
    if(data?.revision!==revision||!sameDiagnosis(result,scope)||result.zone!==vm.live.zone||
       !Object.hasOwn(DIAGNOSIS,result.status)||!['weekly','exception'].includes(result.rule)||
       !Array.isArray(result.nearest)||result.nearest.length>3||!result.nearest.every(row=>validExample(row,scope.date)))return false;
    return result.status==='available'?(validExample(result.slot,scope.date)&&result.slot.startTime===scope.startTime&&result.nearest.length===0):result.slot===null;
  }
  function diagnosisExample(slot){
    const from=drawOffset(slot.start),to=drawOffset(slot.end);
    const row=create('li','diagnose-option');
    row.append(create('strong','diagnose-option-time',`${slot.startTime}–${slot.endTime}`),
      create('span','diagnose-option-offset',` · ${from===to?from:`${from} → ${to}`}`));return row;
  }
  function displayDiagnosis(result){
    const [title,reason]=DIAGNOSIS[result.status],dayRule=result.rule==='exception'?'Исключение на дату':'Рабочая неделя';
    const end=result.endTime?`–${result.endTime}`:'';
    const fromOffset=result.slot?drawOffset(result.slot.start):'',toOffset=result.slot?drawOffset(result.slot.end):'';
    const offset=fromOffset?` · ${fromOffset===toOffset?fromOffset:`${fromOffset} → ${toOffset}`}`:'';
    if(at('diagnose-result'))at('diagnose-result').dataset.status=result.status;
    announce('diagnose-title',title);
    announce('diagnose-summary',`${result.date} · ${result.startTime}${end} · ${result.durationMinutes} мин · шаг ${result.stepMinutes} мин · ${result.zone}${offset} · ${dayRule}.`);
    at('diagnose-details')?.replaceChildren(create('p','diagnose-reason',reason),
      create('p','helper',result.status==='available'?'Проверка доступности не бронирует время.':'Запрос не меняет расписание.'));
    at('diagnose-options')?.replaceChildren(...result.nearest.map(diagnosisExample));
    hidden('diagnose-alternatives',result.nearest.length===0);hidden('diagnose-result',false);
  }
  function ownsDiagnosis(scope,epoch,controller){
    return !controller.signal.aborted&&vm.diagnoseEpoch===epoch&&!vm.ruleDirty&&sameDiagnosis(diagnosisScope(),scope);
  }
  async function runDiagnosis(event){
    event.preventDefault();
    if(!vm.live||vm.busy||vm.ruleDirty||vm.diagnoseController)return;
    const scope=diagnosisScope();
    if(!scope){announce('diagnose-feedback','Укажите дату, местное начало ЧЧ:ММ (не 24:00), длительность 5–480 и шаг 5–120 минут.','error');return;}
    dropDiagnosis();
    const revision=vm.live.revision,epoch=vm.diagnoseEpoch,controller=new AbortController();
    const trigger=event.submitter||document.activeElement,focused=trigger===document.activeElement;
    let completed=false,stale=false;
    vm.diagnoseController=controller;
    announce('diagnose-feedback','Проверяем местное начало без записи…','busy');update();
    try{
      const answer=await getJSON('/api/diagnose','POST',{revision,...scope},controller.signal);
      if(!ownsDiagnosis(scope,epoch,controller)||vm.live.revision!==revision)return;
      if(!diagnosisIsValid(answer,scope,revision))throw new Error('Invalid local diagnosis');
      vm.diagnosis={revision,result:answer.diagnosis};displayDiagnosis(answer.diagnosis);
      announce('diagnose-feedback','Проверка готова. Бронь не создавалась.','success');completed=true;
    }catch(error){
      if(!ownsDiagnosis(scope,epoch,controller))return;
      if(error.status===409&&error.type==='stale'){
        hideDiagnosis();announce('diagnose-feedback','Правила изменились. Читаем актуальную версию…','busy');
        let updated;
        try{updated=await getJSON('/api/state','GET',undefined,controller.signal);}catch(_error){/* Retain date and time. */}
        if(!ownsDiagnosis(scope,epoch,controller))return;
        if(updated){try{applyWorkspace(updated);}catch(_error){/* Keep last usable workspace. */}}
        announce('diagnose-feedback','Правила изменились. Дата и время сохранены; проверьте начало заново.','error');stale=true;
      }else announce('diagnose-feedback',errorText(error),'error');
    }finally{
      if(vm.diagnoseController===controller)vm.diagnoseController=null;
      update();
      if((completed||stale||ownsDiagnosis(scope,epoch,controller))&&sameDiagnosis(diagnosisScope(),scope)&&focused&&
        (document.activeElement===trigger||document.activeElement===document.body)){
        if(completed)at('diagnose-title')?.focus();else focus(at('diagnose-run'));
      }
    }
  }
  const busyLocalFields=['busy-local-start-date','busy-local-start-time','busy-local-end-date','busy-local-end-time'];
  function localScope(){
    const [startDate,startTime,endDate,endTime]=busyLocalFields.map(val);
    if(!validDay(startDate)||!validDay(endDate)||!WALL.test(startTime)||!WALL.test(endTime))return null;
    return {startDate,startTime,endDate,endTime};
  }
  function sameLocalScope(x,y){
    return Boolean(x&&y&&x.startDate===y.startDate&&x.startTime===y.startTime&&x.endDate===y.endDate&&x.endTime===y.endTime);
  }
  function hideBusyLocal(){
    vm.busyLocal=null;vm.busyLocalPicked={start:null,end:null};
    for(const key of ['start','end']){
      const area=at(`busy-local-${key}-options`);
      if(area){area.replaceChildren();delete area.dataset.status;}
    }
    hidden('busy-local-result',true);
  }
  function dropBusyLocal(message='',state=''){
    vm.busyLocalEpoch++;vm.busyLocalController?.abort();vm.busyLocalController=null;hideBusyLocal();
    announce('busy-local-feedback',message,state);
  }
  function resetBusyLocal(close=false){
    dropBusyLocal();
    for(const id of busyLocalFields)if(at(id))at(id).value='';
    if(close&&at('busy-local-panel'))at('busy-local-panel').open=false;
    echoDate('busy-local-start-date');echoDate('busy-local-end-date');
  }
  function editBusyLocal(){
    const active=Boolean(vm.busyLocal||vm.busyLocalController);
    dropBusyLocal(active?'Ввод изменился; проверьте местное время заново.':'');
    echoDate('busy-local-start-date');echoDate('busy-local-end-date');update();
  }
  function chosenBusyPair(){
    const model=vm.busyLocal;
    if(!model)return null;
    const start=model.result.start.choices[vm.busyLocalPicked.start],end=model.result.end.choices[vm.busyLocalPicked.end];
    return start&&end?{start,end}:null;
  }
  function readyLocalChoice(){
    return Boolean(vm.busyLocal&&vm.busyLocal.editor===vm.editor&&vm.busyLocal.revision===vm.live?.revision&&
      vm.busyLocal.result.zone===vm.live.zone&&sameLocalScope(localScope(),vm.busyLocal.scope));
  }
  function updateBusyLocal(){
    const open=Boolean(vm.live&&vm.editor?.kind==='busy'&&at('busy-local-panel')?.open),enabled=open&&!vm.busy,
      stillReady=readyLocalChoice(),pair=chosenBusyPair();
    for(const input of busyLocalFields)allow(input,enabled);
    allow('busy-local-check',enabled&&!vm.busyLocalController&&busyLocalFields.every(id=>Boolean(val(id))));
    allow('busy-local-clear',enabled&&Boolean(vm.busyLocal||vm.busyLocalController||busyLocalFields.some(id=>val(id))));
    allow('busy-local-apply',enabled&&!vm.busyLocalController&&stillReady&&Boolean(pair&&pair.start.utc<pair.end.utc));
    for(const radio of at('busy-local-result')?.querySelectorAll('input.busy-local-choice')||[])radio.disabled=!enabled||!stillReady;
    at('busy-local-result')?.setAttribute('aria-busy',String(Boolean(vm.busyLocalController)));
  }
  function validResolve(data,scope,revision){
    const resolution=data?.resolution;
    if(data?.revision!==revision||resolution?.zone!==vm.live.zone)return false;
    const sizes={nonexistent:0,unique:1,ambiguous:2};
    return ['start','end'].every(key=>{
      const side=resolution[key];
      if(!side||side.date!==scope[`${key}Date`]||side.time!==scope[`${key}Time`]||
        !Object.hasOwn(sizes,side.status)||!Array.isArray(side.choices)||side.choices.length!==sizes[side.status])return false;
      return side.choices.every((choice,index)=>typeof choice.offset==='string'&&/^[+-]\d{2}:[0-5]\d$/.test(choice.offset)&&
        choice.local===`${side.date}T${side.time}${choice.offset}`&&typeof choice.utc==='string'&&
        /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}Z$/.test(choice.utc)&&(!index||side.choices[index-1].utc<choice.utc));
    });
  }
  function makeOffsetChoice(choice,index,key,ambiguous){
    const row=create('label','busy-local-option'),radio=create('input','busy-local-choice');
    radio.type='radio';radio.name=`busy-local-${key}-choice`;radio.value=String(index);radio.dataset.endpoint=key;
    radio.id=`slot-busy-choice-${++vm.sequence}`;row.htmlFor=radio.id;
    const heading=key==='start'?'Начало':'Конец',fold=ambiguous?(index===0?'Первое вхождение · ':'Второе вхождение · '):'';
    radio.setAttribute('aria-label',`${heading}: ${fold}${choice.local}, UTC${choice.offset}`);
    const content=create('span','busy-local-choice-copy');
    content.append(create('strong','busy-local-offset',`${fold}UTC${choice.offset}`),create('span','busy-local-absolute',` · ${choice.local}`));
    row.append(radio,content);return row;
  }
  function drawBusyLocal(result){
    const anyMissing=['start','end'].some(key=>result[key].status==='nonexistent');
    announce('busy-local-title',anyMissing?'Одно из местных времён не существует':'Выберите точные смещения');
    for(const key of ['start','end']){
      const area=at(`busy-local-${key}-options`),side=result[key];
      if(!area)continue;
      area.dataset.status=side.status;
      const statusText=side.status==='ambiguous'?'Это время встречается дважды. Выберите нужное смещение.':
        side.status==='unique'?'Есть одно точное смещение. Выберите его для проверки пары.':'Из-за перевода часов такого местного времени нет.';
      const legend=area.tagName==='FIELDSET'?[create('legend','busy-local-endpoint',key==='start'?'Начало':'Конец')]:[];
      area.replaceChildren(...legend,create('p','helper busy-local-status',statusText),
        ...side.choices.map((choice,index)=>makeOffsetChoice(choice,index,key,side.status==='ambiguous')));
    }
    hidden('busy-local-result',false);
  }
  function selectOffset(event){
    const radio=event.target.closest('input.busy-local-choice');
    if(!radio||!readyLocalChoice()||vm.busy)return;
    const index=Number(radio.value),key=radio.dataset.endpoint;
    if(!['start','end'].includes(key)||!vm.busyLocal.result[key].choices[index])return;
    vm.busyLocalEpoch++;vm.busyLocalController?.abort();vm.busyLocalController=null;
    vm.busyLocalPicked[key]=index;
    const pair=chosenBusyPair();
    announce('busy-local-feedback',pair?(pair.end.utc>pair.start.utc?
      'Пара выбрана. Подставьте значения в ISO-поля; запись появится только после сохранения.':
      'Конец должен быть позже начала по UTC. Выберите другие смещения или часы.'):'Выберите отдельное смещение для другой границы.',pair&&pair.end.utc<=pair.start.utc?'error':'success');
    update();
  }
  function ownsLocal(scope,editor,epoch,controller){
    return !controller.signal.aborted&&vm.busyLocalEpoch===epoch&&vm.editor===editor&&!vm.busy&&!vm.deletion&&
      Boolean(at('busy-local-panel')?.open)&&sameLocalScope(localScope(),scope);
  }
  async function resolveLocal(event,apply=false){
    event.preventDefault();
    const editor=vm.editor;
    if(!vm.live||editor?.kind!=='busy'||vm.busy||vm.busyLocalController||!at('busy-local-panel')?.open)return;
    const scope=localScope();
    if(!scope){announce('busy-local-feedback','Укажите обе календарные даты и время начала и конца в формате ЧЧ:ММ.','error');return;}
    if(apply&&!readyLocalChoice())return;
    const chosen=apply?chosenBusyPair():null;
    if(apply&&(!chosen||chosen.end.utc<=chosen.start.utc))return;
    if(!apply)dropBusyLocal();
    const revision=vm.live.revision,epoch=vm.busyLocalEpoch,controller=new AbortController();
    const trigger=event.currentTarget,focused=trigger===document.activeElement;
    let completed=false,stale=false;
    vm.busyLocalController=controller;
    announce('busy-local-feedback','Проверяем местные часы в сохранённом поясе…','busy');update();
    try{
      const data=await getJSON('/api/busy/resolve','POST',{revision,...scope},controller.signal);
      if(!ownsLocal(scope,editor,epoch,controller)||vm.live.revision!==revision)return;
      if(!validResolve(data,scope,revision))throw new Error('Invalid local time result');
      if(apply){
        if(!data.resolution.start.choices.some(item=>digest(item)===digest(chosen.start))||
           !data.resolution.end.choices.some(item=>digest(item)===digest(chosen.end)))throw new Error('No matching offsets');
        at('busy-start').value=chosen.start.local;at('busy-end').value=chosen.end.local;
        announce('busy-local-feedback','Обе отметки подставлены в ISO-поля. Проверьте и нажмите «Сохранить интервал» отдельно.','success');
        announce('busy-feedback','Значения подставлены, но интервал ещё не сохранён.','success');
      }else{
        vm.busyLocal={editor,revision,scope,result:data.resolution};drawBusyLocal(data.resolution);
        announce('busy-local-feedback',['start','end'].some(key=>data.resolution[key].status==='nonexistent')?
          'Одно время не существует. Измените эту границу; существующие ISO-поля не менялись.':
          'Результат готов. Выберите смещение для начала и конца.','success');
      }
      completed=true;
    }catch(error){
      if(!ownsLocal(scope,editor,epoch,controller))return;
      if(error.status===409&&error.type==='stale'){
        hideBusyLocal();announce('busy-local-feedback','Правила изменились. Сверяем сохранённый пояс…','busy');
        let updated;
        try{updated=await getJSON('/api/state','GET',undefined,controller.signal);}catch(_error){/* Keep operator input. */}
        if(!ownsLocal(scope,editor,epoch,controller))return;
        if(updated){try{applyWorkspace(updated);}catch(_error){/* Keep last usable workspace. */}}
        announce('busy-local-feedback','Правила изменились. Даты и время сохранены; проверьте их снова. ISO-поля не менялись.','error');stale=true;
      }else announce('busy-local-feedback',errorText(error),'error');
    }finally{
      if(vm.busyLocalController===controller)vm.busyLocalController=null;
      update();
      if((completed||stale||ownsLocal(scope,editor,epoch,controller))&&vm.editor===editor&&sameLocalScope(localScope(),scope)&&focused&&
        [trigger,document.body,at('busy-dialog')].includes(document.activeElement)){
        if(completed&&apply)at('busy-start')?.focus();
        else if(completed)at('busy-local-title')?.focus();
        else focus(at('busy-local-check'));
      }
    }
  }
  function giveFile(payload,name){
    const url=URL.createObjectURL(payload),link=create('a');
    link.href=url;link.download=name;document.body.append(link);
    try{link.click();}finally{link.remove();setTimeout(()=>URL.revokeObjectURL(url),30_000);}
  }
  async function showReport(event,forCsv=false){
    event.preventDefault();
    if(!vm.live||vm.busy||vm.ruleDirty||vm.reportController)return;
    const scope=reportScope();
    if(!scope){
      if(!forCsv)announce('preview-feedback','Укажите дату или период до 14 дней в пределах 2000–2099, длительность 5–480 и шаг 5–120 минут.','error');
      return;
    }
    if(forCsv&&!reportReady())return;
    if(!forCsv)dropReport('','',true);
    const controller=new AbortController(),epoch=vm.reportEpoch,revision=vm.live.revision;
    const trigger=forCsv?event.currentTarget:(event.submitter||document.activeElement);
    const hadFocus=trigger===document.activeElement;
    let success=false,stale=false;
    vm.reportController=controller;
    announce('preview-feedback',forCsv?'Готовим CSV выбранной проверки…':'Подбираем окна без записи…','busy');update();
    try{
      if(forCsv){
        const response=await send('/api/suggest','POST',{revision,...scope,format:'csv'},controller.signal,'text/csv');
        const payload=await response.blob();
        if(!ownReport(scope,epoch,controller)||vm.live.revision!==revision||!reportReady())return;
        if(!/^text\/csv(?:;|$)/i.test(response.headers.get('Content-Type')||''))throw new Error('Expected local CSV');
        giveFile(payload,'slot-lab-suggestions.csv');
        announce('preview-feedback','CSV передан браузеру. Ни одно окно не забронировано.','success');
      }else{
        const body=await getJSON('/api/suggest','POST',{revision,...scope},controller.signal);
        if(!ownReport(scope,epoch,controller)||vm.live.revision!==revision)return;
        if(!validReport(body,scope,revision))throw new Error('Invalid slot report');
        vm.report={revision,data:body.suggestions};restoreAvailablePicks(body.suggestions);renderReport();
        announce('preview-feedback','Подбор готов. Правила не менялись, броней нет.','success');
      }
      success=true;
    }catch(error){
      if(!ownReport(scope,epoch,controller))return;
      if(error.status===409&&error.type==='stale')stale=await resolveReportStale(scope,epoch,controller,forCsv);
      else announce('preview-feedback',errorText(error),'error');
    }finally{
      if(vm.reportController===controller)vm.reportController=null;
      update();
      if((success||stale||ownReport(scope,epoch,controller))&&sameScope(reportScope(),scope)&&hadFocus&&
        (document.activeElement===trigger||document.activeElement===document.body)){
        if(stale)focus(at('preview-run'));
        else if(success&&!forCsv)at('preview-title')?.focus();
        else if(!trigger?.disabled)focus(trigger);
      }
    }
  }
  async function downloadBackup(event){
    event.preventDefault();
    if(!vm.live||vm.busy||vm.backupPending)return;
    vm.backupPending=true;update();
    try{
      const response=await send('/api/backup');
      if(!/^application\/json(?:;|$)/i.test(response.headers.get('content-Type')||''))throw new Error('Expected backup JSON');
      giveFile(await response.blob(),'slot-lab-workspace.json');
      announce('status-bar','JSON передан браузеру. Храните локально и восстанавливайте отдельной копией.','success');
    }catch(error){announce('status-bar',errorText(error),'error');}
    finally{vm.backupPending=false;update();}
  }
  function update(){
    const ready=Boolean(vm.live&&!vm.busy),state=vm.live,writing=Boolean(vm.busy);
    hidden('reload-state',false);allow('reload-state',!writing);
    allow('workspace-zone',ready);allow('weekly-save',ready&&vm.ruleDirty);allow('weekly-discard',ready&&vm.ruleDirty);
    for(const field of at('weekly-grid')?.querySelectorAll('input,.interval-remove')||[])field.disabled=!ready;
    for(const add of at('weekly-grid')?.querySelectorAll('.weekday-add')||[]){
      const rows=add.closest('.weekday-group').querySelector('.weekday-intervals');
      add.disabled=!ready||rows.childElementCount>=MAX_INTERVALS;
    }
    allow('exception-open',ready&&state.exceptions.length<MAX_EXCEPTIONS);
    allow('busy-open',ready&&state.busy.length<MAX_BUSY);
    for(const action of document.querySelectorAll('.entry-action'))action.disabled=!ready;
    const ex=vm.editor?.kind==='exception'&&vm.editor,
      busy=vm.editor?.kind==='busy'&&vm.editor,closed=Boolean(at('exception-closed')?.checked);
    allow('exception-date',ready&&Boolean(ex&&!ex.key));allow('exception-closed',ready&&Boolean(ex));
    allow('exception-save',ready&&Boolean(ex));allow('exception-close',vm.busy!=='exception');
    hidden('exception-delete',!ex?.key);allow('exception-delete',ready&&Boolean(ex?.key));
    for(const [area,plus] of [['exception-segments','exception-add-segment'],['exception-breaks','exception-add-break']]){
      const group=at(area);
      allow(plus,ready&&Boolean(ex)&&!closed&&(group?.childElementCount||0)<MAX_INTERVALS);
      for(const field of group?.querySelectorAll('input,.interval-remove')||[])field.disabled=!ready||!ex||closed;
    }
    for(const id of ['busy-start','busy-end','busy-save'])allow(id,ready&&Boolean(busy));
    allow('busy-close',vm.busy!=='busy');hidden('busy-delete',!busy?.key);allow('busy-delete',ready&&Boolean(busy?.key));
    allow('delete-cancel',vm.busy!=='delete');allow('delete-apply',ready&&Boolean(vm.deletion?.valid));
    const canReport=ready&&!vm.ruleDirty&&!vm.reportController;
    allow('preview-run',canReport&&Boolean(val('preview-from')));
    for(const id of ['preview-from','preview-to','preview-duration','preview-step'])allow(id,vm.busy!=='clipboard');
    allow('slot-export',canReport&&Boolean(reportReady()));
    allow('slot-prev',canReport&&Boolean(reportReady())&&vm.page>0);
    allow('slot-next',canReport&&Boolean(reportReady())&&(vm.page+1)*PER_PAGE<vm.report.data.slots.length);
    at('preview-result')?.setAttribute('aria-busy',String(Boolean(vm.reportController)));
    at('backup-download')?.setAttribute('aria-disabled',String(!ready||vm.backupPending));
    updateShortlist();updateDiagnosis();updateBusyLocal();
  }
  function addInterval(list,button){
    if(!list||list.childElementCount>=MAX_INTERVALS||vm.busy)return;
    const row=makeInterval();list.append(row);
    if(button.classList.contains('weekday-add'))ruleEdited();else update();
    row.querySelector('.interval-start')?.focus();
  }
  function removeInterval(trigger,onEdited,plus){
    if(vm.busy)return;
    const row=trigger.closest('.rule-interval');if(!row)return;
    const neighbor=row.nextElementSibling||row.previousElementSibling;
    row.remove();onEdited();focus(neighbor?.querySelector('.interval-start')||plus);
  }

  by('reload-state','click',reloadWorkspace);
  by('rules-form','submit',saveRules);
  by('workspace-zone','change',ruleEdited);
  by('weekly-discard','click',discardRules);
  by('weekly-grid','input',event=>{if(event.target.matches('.interval-start,.interval-end'))ruleEdited();});
  by('weekly-grid','click',event=>{
    const plus=event.target.closest('.weekday-add'),remove=event.target.closest('.interval-remove');
    if(plus)addInterval(plus.closest('.weekday-group').querySelector('.weekday-intervals'),plus);
    else if(remove)removeInterval(remove,ruleEdited,remove.closest('.weekday-group')?.querySelector('.weekday-add'));
  });
  by('exception-open','click',event=>openException(event.currentTarget));
  by('busy-open','click',event=>openBusy(event.currentTarget));
  by('exceptions-list','click',event=>{
    const edit=event.target.closest('button[data-exception-date]');if(edit)openException(edit,edit.dataset.exceptionDate);
  });
  by('busy-list','click',event=>{
    const edit=event.target.closest('button[data-busy-key]');if(edit)openBusy(edit,edit.dataset.busyKey);
  });
  for(const kind of ['exception','busy']){
    by(`${kind}-form`,'submit',event=>saveEditor(event,kind));
    by(`${kind}-delete`,'click',event=>openDelete(event.currentTarget));
    by(`${kind}-close`,'click',()=>{if(vm.busy!==kind)closeEditor(kind);});
    by(`${kind}-dialog`,'cancel',event=>{event.preventDefault();if(!vm.busy&&!vm.deletion)closeEditor(kind);});
    by(`${kind}-dialog`,'close',()=>{if(!at(`${kind}-dialog`)?.open&&!vm.busy&&!vm.deletion&&vm.editor?.kind===kind)closeEditor(kind);});
  }
  by('exception-closed','change',showExceptionFields);
  for(const type of ['input','change'])by('exception-date',type,()=>echoDate('exception-date'));
  for(const [scope,plus] of [['exception-segments','exception-add-segment'],['exception-breaks','exception-add-break']]){
    by(plus,'click',event=>addInterval(at(scope),event.currentTarget));
    by(scope,'click',event=>{
      const remove=event.target.closest('.interval-remove');if(remove)removeInterval(remove,update,at(plus));
    });
  }
  by('delete-form','submit',commitDelete);
  by('delete-cancel','click',()=>{if(vm.busy!=='delete')leaveDelete();});
  by('delete-dialog','cancel',event=>{event.preventDefault();if(vm.busy!=='delete')leaveDelete();});
  by('delete-dialog','close',()=>{if(!at('delete-dialog')?.open&&vm.busy!=='delete')leaveDelete();});
  by('preview-form','submit',showReport);
  by('slot-export','click',event=>showReport(event,true));
  for(const id of ['preview-from','preview-to','preview-duration','preview-step']){
    by(id,'input',reportFieldsEdited);
    by(id,'change',()=>{
      if((vm.report&&!reportReady())||vm.reportController)reportFieldsEdited();
      else{echoDate('preview-from');echoDate('preview-to');update();}
    });
  }
  for(const [id,delta] of [['slot-prev',-1],['slot-next',1]])by(id,'click',event=>{
    if(!reportReady())return;
    const trigger=event.currentTarget,focused=trigger===document.activeElement;
    vm.page=Math.max(0,vm.page+delta);renderReportPage();update();
    if(focused&&trigger.disabled)focus(at('slot-page'));
  });
  by('slot-list','change',shortlistChanged);
  by('shortlist-clear','click',()=>{
    if(vm.busy)return;
    vm.retainedPicks=null;resetShortlist('Выбор очищен.','success');update();
    focus(at('slot-list')?.querySelector('input.slot-pick'),'preview-title');
  });
  by('shortlist-comparison-zone','change',()=>{
    if(vm.busy)return;
    cancelSharePreview('Пояс сравнения изменился. Отметки сохранены; подготовьте текст заново.');update();
  });
  for(const [id,mode] of [['shortlist-verify','verify'],['shortlist-copy','copy'],['shortlist-download','download']]){
    by(id,'click',event=>runShortlist(event,mode));
  }
  by('diagnose-form','submit',runDiagnosis);
  by('diagnose-clear','click',resetDiagnosis);
  for(const id of ['diagnose-date','diagnose-start','diagnose-duration','diagnose-step']){
    by(id,'input',editDiagnosis);
    by(id,'change',()=>{
      if((vm.diagnosis&&!sameDiagnosis(diagnosisScope(),vm.diagnosis.result))||vm.diagnoseController)editDiagnosis();
      else{echoDate('diagnose-date');update();}
    });
  }
  const busyPanel=at('busy-local-panel');
  if(busyPanel){
    // Native details may coalesce rapid close/reopen into one toggle. Observe a real close,
    // not only the final state, so an old resolution can never reuse the reopened view.
    const observer=new MutationObserver(changes=>{
      if(changes.some(change=>change.oldValue!==null))dropBusyLocal();
      update();
    });
    observer.observe(busyPanel,{attributes:true,attributeFilter:['open'],attributeOldValue:true});
  }
  for(const id of busyLocalFields){
    by(id,'input',editBusyLocal);
    by(id,'change',()=>{
      if((vm.busyLocal&&!readyLocalChoice())||vm.busyLocalController)editBusyLocal();
      else{echoDate('busy-local-start-date');echoDate('busy-local-end-date');update();}
    });
  }
  for(const field of ['busy-start','busy-end'])by(field,'input',()=>{
    if(vm.busyLocal||vm.busyLocalController){dropBusyLocal('ISO-поле изменено вручную; проверьте местные часы заново при необходимости.');update();}
  });
  by('busy-local-check','click',event=>resolveLocal(event));
  by('busy-local-apply','click',event=>resolveLocal(event,true));
  by('busy-local-clear','click',()=>{
    if(vm.busy)return;
    resetBusyLocal();announce('busy-local-feedback','Поля помощника очищены. ISO-поля не менялись.','success');update();
    focus(at('busy-local-start-date'));
  });
  for(const key of ['start','end'])by(`busy-local-${key}-options`,'change',selectOffset);
  by('backup-download','click',downloadBackup);
  update();reloadWorkspace();
})();
