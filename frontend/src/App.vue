<script setup>
import { computed, nextTick, onMounted, reactive, ref, watch } from 'vue'
import Icon from './components/AppIcon.vue'
import MessageText from './components/MessageText.vue'
import { api, percent, score, validateEval, validateReport, validDialogMean, downloadJson } from './lib/api'
import evalCases from './lib/medical-eval-cases.json'
import { describeSuite, runBatchedEval } from './lib/evaluation.js'
const uid=()=>globalThis.crypto?.randomUUID?.()||Date.now().toString(36)+Math.random().toString(36).slice(2)
const view=ref('chat'),menu=ref(false),toast=ref('')
const user='visitor_'+uid()
function readSessions() {
 try {
  const saved=JSON.parse(sessionStorage.getItem('neurol.sessions') || '[]')
  return Array.isArray(saved) ? saved.filter(s=>s?.id && Array.isArray(s.messages)) : []
 } catch { return [] }
}
const sessions=ref(readSessions())
watch(sessions, list=>{
 try {
  sessionStorage.removeItem('neurol.sessions')
  sessionStorage.setItem('neurol.sessions', JSON.stringify(list))
 } catch { /* 浏览器禁用存储或空间不足时仅保留内存中的记录。 */ }
}, {deep:true})
const deleteDialog=ref(null), pendingDelete=ref(null)
const active=ref(sessions.value[0]?.id||''),current=computed(()=>sessions.value.find(s=>s.id===active.value))
const draft=ref(''),messagesEl=ref(null),busy=reactive({}),errors=reactive({})
const health=ref(null),monitor=ref(null),count=ref(null),skills=ref(null),updated=ref('')
const ready=computed(()=>health.value?.status==='ok' && health.value?.mode==='medical')
const trace=ref(null),traceId=ref(''),traces=ref([])
const query=ref(''),topK=ref(5),searchData=ref(null),title=ref(''),content=ref('')
const evalBody=ref(JSON.stringify(evalCases,null,2)),report=ref(null),imported=ref(false)
const evalProgress=ref(null)
const evalStats=computed(()=>{try{return describeSuite(JSON.parse(evalBody.value))}catch{return null}})
const judgeUnavailable=computed(()=>health.value?.judge_available===false && evalStats.value?.replyCount>0)
const last=computed(()=>[...(current.value?.messages||[])].reverse().find(m=>m.result)?.result)
const intent=computed(()=>report.value?.results?.find(r=>r.test_id==='intent_recognition'))
const dialogs=computed(()=>report.value?.results?.filter(r=>r.test_id?.startsWith('dialog_'))||[])
const failures=computed(()=>dialogs.value.filter(r=>r.metadata?.judge_failed).length)
const means=computed(()=>['relevance','accuracy','completeness','helpfulness'].map(key=>{
return{key,label:({relevance:'相关性',accuracy:'准确性（模型评分）',completeness:'完整性',helpfulness:'有用性'})[key],value:validDialogMean(dialogs.value,key)}
}))
const nav=[{id:'chat',icon:'chat',name:'健康咨询',sub:'HEALTH CONSULTATION'},{id:'knowledge',icon:'book',name:'医疗资料',sub:'REFERENCE LIBRARY'},{id:'traces',icon:'trace',name:'调用追踪',sub:'TRACES'},{id:'monitor',icon:'chart',name:'运行监控',sub:'MONITORING'},{id:'evaluation',icon:'flask',name:'效果评测',sub:'EVALUATION'}]
const currentNav=computed(()=>nav.find(n=>n.id===view.value))
const agents=[
 {key:'general_health',name:'健康咨询',icon:'chat',color:'mint',text:'了解健康常识，准备就医沟通',prompt:'什么是睡眠卫生？平时能怎么做？'},
 {key:'triage',name:'预检分诊',icon:'pulse',color:'blue',text:'描述不适，了解可咨询的科室',prompt:'咳嗽好几天了，应该咨询哪个科？'},
 {key:'medication',name:'用药咨询',icon:'pill',color:'violet',text:'了解药品用途及注意事项',prompt:'奥司他韦是治疗什么的？'},
 {key:'appointment',name:'挂号预约',icon:'calendar',color:'amber',text:'了解医院入口与到院材料',prompt:'第一次线上挂号，到医院要带什么材料？'},
]
const shortcuts=[...agents.slice(1),{key:'report_query',name:'报告准备',icon:'book',color:'teal',text:'理解报告术语，整理复诊问题',prompt:'检验报告里的参考区间和箭头是什么意思？'},agents[0]]
const intentNames={
 health_education:'健康科普',symptom_query:'症状咨询', medication_query:'用药问题', appointment:'预约挂号',
 report_query:'检查报告', emergency:'急症提醒', greeting:'问候', other:'待明确',
}
const intentName=value=>intentNames[value]||value
const agentName=value=>agents.find(agent=>agent.key===value)?.name||({escalation:'急症提醒',general:'咨询入口',medical_composer:'合并回答',medical_intent:'意图识别'})[value]||value
const agentNames = result => (result?.agent_types?.length ? result.agent_types : [result?.agent_type]).map(agentName).join(' · ')
const isEmergency=result=>result?.intent==='emergency' && result?.urgency==='CRITICAL'
function visibleMessage(message) {
 if (message.role !== 'assistant' || !message.result?.reply_mode) return message.content
 // 页面输入区已有常驻说明，复制消息和导出时仍保留完整文案。
 return message.content.replace(/\n\n本助手提供健康信息和就医引导，不替代医生诊断或处方。$/, '')
}
const replyModeName=value=>({
 greeting:'接待',closing:'致谢',capabilities:'功能介绍',out_of_scope:'服务范围',guidance:'咨询引导',
 mixed:'协作回答',model:'模型生成',model_general:'模型科普 · 未核对',clarification:'信息待确认',
 reference:'资料直出',reference_fallback:'模型回退 · 资料直出',emergency:'即时急症提醒',
})[value]
const reasonName=value=>({
 disabled:'模型回复未启用',timeout:'模型请求超时',model_http:'模型服务返回异常',model_error:'模型连接或处理异常',
 incomplete:'回复生成中断',invalid_output:'回复格式异常',safety:'触发安全校验',missing_topic:'缺少本轮关键内容',
 evidence_mismatch:'与参考资料不一致',no_evidence:'缺少可核对的资料',agent_error:'岗位暂不可用',
})[value]||'未能生成有效答复'
const publicSources=result=>(result?.sources||[]).filter(source=>typeof source?.url==='string' && source.url.startsWith('https://'))
let toastTimer
function notify(s){toast.value=s;clearTimeout(toastTimer);toastTimer=setTimeout(()=>toast.value='',4500)}
function newSession() {
 if(busy.chat || busy.remove) return
 const session = {id:uid(), title:'新咨询', messages:[], createdAt:new Date().toISOString()}
 sessions.value.unshift(session)
 select(session)
}
function select(session) {
 if(busy.chat || busy.remove) return
 active.value=session.id
 draft.value=''
 trace.value=null
 view.value='chat'
 menu.value=false
 scroll()
}
if(!current.value) newSession()
function askDelete(session) {
 if (busy.chat || busy.remove) return
 errors.remove=''
 pendingDelete.value=session
 deleteDialog.value.showModal()
}
async function removeSession() {
 const session=pendingDelete.value
 if(!session || busy.chat || busy.remove) return
 await run('remove', async()=>{
  if(session.messages.length) {
   const result = await api('/conversations/'+encodeURIComponent(session.id), {method:'DELETE', timeout:20000})
   if(!result.deleted) throw new Error('删除尚未完成，请重试。')
  }
  const index=sessions.value.findIndex(item=>item.id===session.id)
  if(index<0) return
  sessions.value.splice(index,1)
  const deletedIds=new Set(session.messages.map(m=>m.result?.request_id).filter(Boolean))
  traces.value=traces.value.filter(item=>!deletedIds.has(item.request_id))
  if(deletedIds.has(traceId.value)) {
   trace.value=null
   traceId.value=''
  }
  if(active.value===session.id) {
   active.value=sessions.value[index]?.id || sessions.value.at(-1)?.id || ''
   draft.value=''
   trace.value=null
  }
  pendingDelete.value=null
  deleteDialog.value.close()
  notify('会话已删除')
 })
 if(!sessions.value.length) newSession()
}
async function run(k,fn){if(busy[k])return;busy[k]=true;errors[k]='';try{return await fn()}catch(e){errors[k]=e.message}finally{busy[k]=false}}
async function checkHealth(){
 await run('health',async()=>{
  health.value=null
  health.value=await api('/health',{timeout:10000})
  if(!ready.value)throw new Error('当前后端未运行 Neurol 医疗模式。请连接新版后端后重试。')
 })
}
async function loadMonitor(){await run('monitor',async()=>{monitor.value=await api('/monitor',{timeout:15000});updated.value=new Date().toLocaleTimeString('zh-CN')})}
async function loadStats(){await run('stats',async()=>{count.value=(await api('/knowledge/stats',{timeout:15000})).total_chunks})}
async function loadSkills(){await run('skills',async()=>{skills.value=await api('/skills',{timeout:15000})})}
async function loadTraces(){await run('traces',async()=>{traces.value=(await api('/trace/tools?limit=30',{timeout:15000})).items||[]})}
function go(id){view.value=id;menu.value=false;if(id==='monitor')loadMonitor();if(id==='traces')loadTraces();if(id==='knowledge'){loadStats();loadSkills()}}
async function scroll(){await nextTick();messagesEl.value?.scrollTo({top:messagesEl.value.scrollHeight,behavior:'smooth'})}
async function send(){
 const text=draft.value.trim();if(!text||busy.chat||busy.remove||!current.value||!ready.value)return
 const s=current.value;if(s.messages.length>=200){notify('当前会话已达到 200 条消息，请新建咨询。');return}
 const history=s.messages.filter(m=>m.role==='user'||m.role==='assistant').slice(-6)
  .map(({role,content})=>({role,content:content.slice(0,8000)}))
 if(!s.messages.length)s.title=text.slice(0,24)
 s.messages.push({id:uid(),role:'user',content:text});draft.value='';scroll()
 await run('chat',async()=>{try{
 const result=await api('/chat',{method:'POST',body:{message:text,user_id:user,conv_id:s.id,history}})
 s.messages.push({id:uid(),role:'assistant',content:result.response||'本次返回了空回复，请查看调用记录。',result});scroll()
 if(result.request_id)await findTrace(result.request_id)
 }catch(e){s.messages.push({id:uid(),role:'error',content:e.message,retry:text});throw e}})
 scroll();loadMonitor()
}
function enter(e){if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();send()}}
async function findTrace(id=traceId.value){if(!id.trim())return;traceId.value=id;trace.value=null;await run('trace',async()=>{trace.value=await api('/trace/tool/'+encodeURIComponent(id),{timeout:15000})})}
function showTrace(id){go('traces');findTrace(id)}
async function copy(s){try{await navigator.clipboard.writeText(s);notify('已复制')}catch{notify('请选中文字手动复制。')}}
async function search(){if(!query.value.trim())return;searchData.value=null;await run('search',async()=>{searchData.value=await api('/search?'+new URLSearchParams({query:query.value,top_k:String(topK.value)}),{method:'POST'})})}
async function addDoc(){if(!title.value.trim()||!content.value.trim())return;await run('ingest',async()=>{const d=await api('/knowledge/add',{method:'POST',body:{documents:[{title:title.value.trim(),content:content.value.trim()}]}});count.value=d.total_chunks;title.value='';content.value='';notify(d.message||'知识已添加')})}
async function upload(e){const f=e.target.files?.[0];e.target.value='';if(!f||busy.ingest)return;if(!/\.(txt|md|json)$/i.test(f.name)||f.size>10*1024*1024){errors.ingest='请选择不超过 10 MB 的 TXT、MD 或 JSON 文件。';return}await run('ingest',async()=>{const body=new FormData();body.append('file',f,f.name.replace(/\.[^.]+$/,ext=>ext.toLowerCase()));const d=await api('/knowledge/upload',{method:'POST',body});count.value=d.total_chunks;notify(d.message||'文件已导入')})}
async function reloadSkills(){await run('skills',async()=>{skills.value=await api('/skills/reload',{method:'POST',timeout:15000});notify('能力配置已重新加载')})}
async function evaluate(){await run('eval',async()=>{
 if(!ready.value)throw new Error('请先连接 Neurol 医疗后端。')
 if(judgeUnavailable.value)throw new Error('请配置后端模型密钥，或清空 dialog_cases 以仅运行意图评测。')
 const body=validateEval(JSON.parse(evalBody.value));report.value=null;imported.value=false;evalProgress.value=null
 try{report.value=await runBatchedEval(body,{runId:uid(),request:payload=>api('/eval/run',{method:'POST',body:payload,timeout:900000}),onProgress:p=>{evalProgress.value=p}});notify('全部评测完成')}
 catch(e){if(e.partialReport)report.value=e.partialReport;throw e}
})}
async function importReport(e){const f=e.target.files?.[0];e.target.value='';if(!f)return;if(f.size>10*1024*1024){errors.import='报告超过 10 MB。';return}await run('import',async()=>{report.value=validateReport(JSON.parse(await f.text()));imported.value=true;errors.eval='';notify('历史报告已载入，没有发起模型调用')})}
onMounted(checkHealth)
</script>
<template>
<div class="workspace">
 <button v-if="menu" class="scrim" aria-label="关闭导航" @click="menu=false"></button>
 <aside :class="['sidebar',{open:menu}]">
  <a href="#" class="brand" @click.prevent="go('chat')"><span class="logo neurol-logo"><Icon name="pulse" :size="21"/></span><span>Neurol<small>健康咨询助手</small></span></a>
  <button class="new-chat" @click="newSession" :disabled="busy.chat"><Icon name="plus"/>新建咨询</button>
  <div class="nav-caption">工作空间</div>
  <nav aria-label="主导航"><button v-for="n in nav" :key="n.id" :class="{selected:view===n.id}" @click="go(n.id)"><Icon :name="n.icon"/>{{n.name}}<span v-if="n.id==='chat'" class="nav-count">{{sessions.length}}</span></button></nav>
  <div class="history">
   <div class="nav-caption">最近咨询<span>本标签页</span></div>
   <div class="session-row" v-for="s in sessions" :key="s.id" :class="{chosen:s.id===active&&view==='chat'}">
    <button class="session-open" :disabled="busy.chat||busy.remove" @click="select(s)"><Icon name="chat" :size="15"/><span>{{s.title}}</span></button>
    <button class="session-delete" :disabled="busy.chat||busy.remove" :aria-label="'删除会话 '+s.title" title="删除会话" @click="askDelete(s)"><Icon name="trash" :size="16"/></button>
   </div>
  </div>
  <div class="sidebar-bottom"><div class="avatar">我</div><div><strong>我的咨询</strong><small>{{sessions.length}} 个会话</small></div></div>
 </aside>
 <dialog class="delete-dialog" ref="deleteDialog" aria-labelledby="delete-heading" @cancel="busy.remove && $event.preventDefault()">
  <h2 id="delete-heading">删除这条咨询？</h2>
  <p>“{{pendingDelete?.title}}”的消息、服务端会话记忆及调用记录将被删除，无法恢复。</p>
  <p role="alert" class="error" v-if="errors.remove">{{errors.remove}}</p>
  <div class="delete-actions">
   <button class="button subtle" autofocus :disabled="busy.remove" @click="deleteDialog.close()">取消</button>
   <button class="button remove-confirm" :disabled="busy.remove" @click="removeSession">{{busy.remove?'删除中…':'确认删除'}}</button>
  </div>
 </dialog>
 <div class="main">
  <header class="topbar"><div class="breadcrumbs"><button class="icon-button mobile-menu" aria-label="打开导航" @click="menu=true"><Icon name="menu"/></button><span>Neurol</span><span class="slash">/</span><strong>{{currentNav.name}}</strong></div><div class="top-actions"><button class="health-pill" :disabled="busy.health" @click="checkHealth"><i :class="{online:ready}"></i>{{busy.health?'连接中':ready?'服务已连接':'服务未连接'}}<Icon name="refresh" :size="13"/></button></div></header>
  <div v-if="toast" class="toast" role="status"><Icon name="check" :size="18"/>{{toast}}</div>
  <div v-if="errors.health" class="connection-banner" role="alert"><Icon name="bolt" :size="18"/>{{errors.health}} 启动服务后点击右上角重连。</div>
  <template v-if="view==='chat'">
   <div class="chat-heading"><h1>健康咨询</h1><button class="button subtle" :disabled="!current?.messages.length" @click="downloadJson('neurol-conversation.json',current)"><Icon name="download" :size="16"/>导出对话</button></div>
   <div class="chat-layout">
    <section class="chat-panel">
     <div class="chat-panel-bar"><span><i class="blue-dot"></i>{{current?.title}}</span><small>当前会话</small></div>
     <div class="medical-emergency-strip">
      <Icon name="pulse" :size="18"/><p>如突然胸痛、呼吸困难或失去意识，请立即联系当地急救。</p>
      <a href="tel:120" aria-label="拨打中国大陆急救电话 120">中国大陆 120</a>
     </div>
     <div class="messages" ref="messagesEl" aria-live="polite">
      <div v-if="!current?.messages.length" class="welcome medical-welcome">
       <div class="health-emblem"><Icon name="pulse" :size="30"/></div>
       <h2>今天想了解什么？</h2>
       <p>可以直接描述问题，也可以从下面的示例开始。</p>
       <div class="medical-shortcuts">
        <button v-for="a in shortcuts" :key="a.key" @click="draft=a.prompt">
         <span :class="['agent-icon',a.color]"><Icon :name="a.icon"/></span>
         <span><strong>{{a.name}}</strong><small>{{a.text}}</small></span>
         <Icon class="shortcut-arrow" name="chevron" :size="14"/>
        </button>
       </div>
      </div>
      <article v-for="m in current?.messages" :key="m.id" :class="['message',m.role,{urgent:isEmergency(m.result)}]">
       <div class="message-avatar">{{m.role==='user'?'我':m.role==='error'?'!':'N'}}</div>
       <div class="message-body">
        <div class="message-author">{{m.role==='user'?'你':m.role==='error'?'请求未完成':'Neurol'}}<small v-if="m.result">{{agentNames(m.result)}}</small></div>
        <MessageText :text="visibleMessage(m)"/>
        <p class="muted" v-for="doc in m.result?.sources?.filter(item=>!item.url)" :key="doc.title">导入资料 · {{doc.title}}（请向医院核实）</p>
        <ul v-if="publicSources(m.result).length" class="medical-sources" aria-label="参考资料">
         <li v-for="source in publicSources(m.result)" :key="source.url"><a :href="source.url" target="_blank" rel="noopener noreferrer">{{source.title}}</a></li>
        </ul>
        <div v-if="m.result" class="message-foot">
         <span :class="['tag',{red:isEmergency(m.result)}]">{{intentName(m.result.intent)}}</span>
         <span v-if="m.result.knowledge_used" class="tag">已检索参考资料</span>
         <span v-if="m.result.memory_status==='client_history'" class="tag amber">已使用本页历史</span>
         <span v-if="replyModeName(m.result.reply_mode)" class="tag" :title="m.result.reply_model || undefined">{{replyModeName(m.result.reply_mode)}}</span>
         <span v-if="m.result.reply_model && !['model','model_general','mixed'].includes(m.result.reply_mode)" class="tag">模型生成</span>
         <a v-if="isEmergency(m.result) && m.result.emergency_action==='call'" class="call-emergency" href="tel:120">拨打 120（中国大陆）</a>
         <button @click="copy(m.content)" aria-label="复制回答"><Icon name="copy" :size="14"/></button>
         <button v-if="m.result.request_id" @click="showTrace(m.result.request_id)">查看调用<Icon name="chevron" :size="12"/></button>
        </div>
        <button v-if="m.retry" class="text-button" @click="draft=m.retry">重新编辑问题</button>
       </div>
      </article>
      <div v-if="busy.chat" class="waiting"><span class="loader"></span>Agent 正在处理，请稍候…</div>
     </div>
     <form class="composer" @submit.prevent="send"><textarea v-model="draft" rows="2" maxlength="8000" aria-label="输入咨询问题" placeholder="例如：第一次线上挂号，需要准备什么？" :disabled="busy.chat" @keydown="enter"></textarea><div class="composer-bottom"><span>请勿输入姓名、证件号或完整病历<span class="composer-shortcut"> · Enter 发送</span></span><button class="send-button" type="submit" :disabled="busy.chat||!draft.trim()||!ready" aria-label="发送消息"><Icon name="send"/></button></div></form><div class="chat-disclaimer">健康信息仅供参考，不替代医生诊断和处方。{{health?.reply_generation_enabled?'模型参与分类、检索与回复。':'当前未启用模型回复。'}}可在左侧删除会话记忆。</div>
    </section>
    <aside class="insight-panel">
     <div class="insight-title"><span>咨询分工</span></div>
     <div v-for="a in agents" :key="a.key" class="agent-row"><span :class="['agent-avatar',a.color]"><Icon :name="a.icon" :size="16"/></span><div><strong>{{a.name}}</strong><small>{{a.text}}</small></div><span v-if="last?.agent_types?.includes(a.key)" class="active-label">{{last.primary_agent===a.key?'主答':'协作'}}</span></div>
     <div class="insight-divider"></div><div class="insight-title"><span>本次处理</span><Icon name="trace" :size="17"/></div>
     <div v-if="last" class="request-info"><dl><div><dt>识别意图</dt><dd>{{intentName(last.intent)}}</dd></div><div><dt>处理角色</dt><dd>{{agentNames(last)}}</dd></div><div><dt>紧急度</dt><dd>{{last.urgency}}</dd></div><div><dt>处理耗时</dt><dd>{{((last.latency_ms||0)/1000).toFixed(2)}} s</dd></div></dl><button class="button full subtle" @click="showTrace(last.request_id)">查看调用记录<Icon name="chevron" :size="15"/></button></div>
     <div v-else class="insight-empty"><span class="trace-visual"><i></i><b></b><i></i><b></b><i></i></span><p>从一条消息开始</p><small>意图、路由与工具记录<br/>将在回复后显示。</small></div>
     <div class="knowledge-tip"><Icon name="book" :size="22"/><strong>查看医疗参考资料</strong><p>浏览科室介绍、就诊流程和公开药品说明书。</p><button @click="go('knowledge')">打开医疗资料<Icon name="chevron" :size="14"/></button></div>
     <div class="session-note"><small>记录保存在本标签页。服务端短期消息保留 24 小时，长期记忆保存咨询主题及表达偏好。</small></div>
    </aside>
   </div>
  </template>
  <div v-else class="content-page">
   <div class="page-heading">
    <div><h1>{{currentNav.name}}</h1><p>{{({knowledge:'查阅公开医疗资料，或导入医院发布的参考文档。',traces:'查看意图、处理角色和资料调用。',monitor:'查看各角色和工具的运行状态。',evaluation:'用合成场景验证医疗路由与回复。'})[view]}}</p></div>
    <button v-if="view==='monitor'||view==='traces'" class="button" :disabled="busy[view]" @click="view==='monitor'?loadMonitor():loadTraces()"><Icon name="refresh" :size="16"/>刷新</button>
   </div>
   <template v-if="view==='knowledge'">
    <div class="metric-strip">
     <div><span class="metric-icon blue"><Icon name="book"/></span><div><small>资料片段</small><strong>{{count??'—'}}</strong></div></div>
     <div><span class="metric-icon violet"><Icon name="bolt"/></span><div><small>已加载 Skills</small><strong>{{skills?.count??'—'}}</strong></div></div>
    </div>
    <div class="two-col">
     <section class="card">
      <div class="card-heading"><h2>检索医疗资料</h2><Icon name="search"/></div>
      <form @submit.prevent="search">
       <label>关键词<input v-model="query" placeholder="例如：检验报告参考区间" maxlength="2000"/></label>
       <div class="row"><label class="compact-label">返回数量<select v-model.number="topK"><option v-for="n in [3,5,10]" :key="n">{{n}}</option></select></label>
       <button class="button primary" :disabled="busy.search||!query.trim()||!ready">{{busy.search?'检索中…':'检索'}}</button></div>
      </form>
      <p v-if="errors.search" class="error" role="alert">{{errors.search}}</p>
      <div v-if="searchData" class="results">
       <article v-for="(r,i) in searchData.results" :key="i" class="search-result">
        <strong>{{r.title||'未命名资料'}}</strong>
        <small v-if="r.source_url?.startsWith('https://')"><a class="medical-source-link" :href="r.source_url" target="_blank" rel="noopener noreferrer">查看资料出处</a></small>
        <MessageText :text="r.content"/>
       </article>
       <p v-if="!searchData.results?.length" class="empty-inline">没有检索到资料，请试试具体的药名或科室。</p>
      </div>
     </section>
     <section class="card">
      <div class="card-heading"><h2>导入公开资料</h2></div>
      <p class="muted">匹配的挂号、签到和查报告流程可用于咨询，并注明导入来源。请勿上传病历或报告原件。</p>
      <form @submit.prevent="addDoc">
       <label>标题<input v-model="title" placeholder="例如：门诊签到须知" maxlength="200"/></label>
       <label>正文<textarea v-model="content" rows="6" placeholder="粘贴医院公开发布的流程说明"></textarea></label>
       <button class="button primary full" :disabled="busy.ingest||!title.trim()||!content.trim()||!ready">{{busy.ingest?'导入中…':'添加到资料库'}}</button>
      </form>
      <div class="upload-zone"><strong>TXT / MD / JSON · 最大 10 MB</strong><label class="button subtle file-label">选择文件<input type="file" accept=".txt,.md,.json" :disabled="busy.ingest||!ready" @change="upload"/></label></div>
      <p v-if="errors.ingest" class="error" role="alert">{{errors.ingest}}</p>
     </section>
    </div>
    <section class="card section-gap">
     <div class="card-heading"><h2>医疗咨询 Skills</h2><button class="button subtle" :disabled="busy.skills||!ready" @click="reloadSkills"><Icon name="refresh" :size="15"/>重新加载</button></div>
     <p v-if="errors.skills||errors.stats" class="error">{{errors.skills||errors.stats}}</p>
     <div class="skill-grid">
      <article v-for="s in skills?.skills" :key="s.name">
       <Icon name="bolt"/><strong>{{s.name}}</strong><p>{{s.description}}</p>
       <span class="tag">{{s.agents?.map(agentName).join(' / ')||'共享规范'}}</span>
       <details v-if="s.keywords?.length" class="skill-keywords">
        <summary>{{s.keyword_mode==='prefer'?'优先匹配词':'关键词'}} · {{s.keywords.length}}</summary>
        <p>{{s.keywords.join('、')}}</p>
       </details>
      </article>
     </div>
     <p v-for="e in skills?.errors" :key="e" class="error">{{e}}</p>
    </section>
   </template>
   <template v-if="view==='traces'">
    <p v-if="trace?.trace?.reply_model" class="muted">回复生成模型 {{trace.trace.reply_model}}</p>
    <p v-if="trace?.trace?.composition?.mode" class="muted">
     <strong>最终汇总</strong> · {{trace.trace.composition.mode === 'model' ? '模型合并、去重与冲突处理' : '规则合并与去重'}}
     <span v-if="trace.trace.composition.reason === 'validation'">（模型结果未通过校验）</span>
     <span v-else-if="trace.trace.composition.reason === 'conflict'">（汇总存在冲突，保留原始依据）</span>
     <span v-else-if="trace.trace.composition.reason === 'disabled'">（模型回复未启用）</span>
     <span v-else-if="trace.trace.composition.reason === 'fixed_only'">（保留原始资料）</span>
     <span v-else-if="trace.trace.composition.reason">（{{trace.trace.composition.reason}}）</span>
     <span v-if="trace.trace.composition.conflicts"> · 有待核验事项</span>
    </p>
    <p v-for="r in trace?.trace?.agent_replies" :key="r.agent + r.intent" class="muted">
     <strong>{{agentName(r.agent)}}</strong> · {{intentName(r.intent)}} · {{replyModeName(r.mode) || r.mode}}
     <span v-if="r.model"> · {{r.model}}</span>
     <span v-if="r.fallback_reason" class="tag amber">{{reasonName(r.fallback_reason)}}</span>
    </p>
    <div class="two-col traces-layout"><section class="card"><div class="card-heading"><h2>最近请求</h2><span class="tag">{{traces.length}} 条</span></div><p class="muted">记录保存在服务进程中，重启后会清空。</p><p v-if="errors.traces" class="error">{{errors.traces}}</p><button v-for="r in traces" :key="r.request_id" :class="['trace-row',{chosen:traceId===r.request_id}]" @click="findTrace(r.request_id)"><span class="trace-row-icon"><Icon name="trace"/></span><span><strong>{{r.intent||'未知意图'}}</strong><small>{{r.request_id}} · {{r.primary_agent}}</small></span><span>{{((r.latency_ms||0)/1000).toFixed(1)}} s<Icon name="chevron" :size="14"/></span></button><p v-if="!traces.length&&!busy.traces" class="empty-inline">暂无记录，先发起一次对话。</p></section>
    <section class="card"><div class="card-heading"><h2>请求详情</h2></div><form class="inline-form" @submit.prevent="findTrace()"><input v-model="traceId" placeholder="输入 request_id" aria-label="请求 ID"/><button class="button" :disabled="busy.trace||!traceId.trim()">查询</button></form><p v-if="errors.trace" class="error">{{errors.trace}}</p><div v-if="trace?.found"><dl class="trace-summary"><div><dt>主 Agent</dt><dd>{{agentName(trace.trace.primary_agent)}}</dd></div><div v-if="trace.trace.supporting_agents?.length"><dt>协作 Agent</dt><dd>{{trace.trace.supporting_agents.map(agentName).join('、')}}</dd></div><div><dt>意图</dt><dd>{{trace.trace.intent}}</dd></div><div><dt>已用工具</dt><dd>{{trace.trace.tools_used?.join('、')||'无'}}</dd></div></dl><details v-for="(c,i) in trace.trace.tool_calls" :key="i" open class="tool-call"><summary><strong>{{c.agent_type ? agentName(c.agent_type) + ' · ' : ''}}{{c.tool_name}}</strong><span :class="['tag',!c.success||c.result_success===false?'red':'green']">{{!c.success||c.result_success===false?'失败':'成功'}}</span></summary><small>{{c.agent_type}} · {{c.latency_ms??'—'}} ms{{c.cached?' · 缓存命中':''}}{{c.reranked?' · 已重排':''}}</small><pre>{{JSON.stringify(c.input,null,2)}}</pre><p v-if="c.error" class="error">{{c.error}}</p></details><p v-if="!trace.trace.tool_calls?.length" class="empty-inline">本次未记录到工具调用。</p><button class="button subtle" @click="downloadJson('trace-'+traceId+'.json',trace)"><Icon name="download" :size="16"/>导出完整记录</button></div><p v-else-if="trace" class="empty-inline">没有找到此请求，记录可能已过期或服务已重启。</p><div v-else class="empty-box"><Icon name="trace" :size="34"/><p>选择一条请求，查看执行过程</p></div></section></div>
   </template>
   <template v-if="view==='monitor'">
    <p v-if="errors.monitor" class="error" role="alert">{{errors.monitor}}</p><div class="metric-strip monitor-metrics"><div><span class="metric-icon blue"><Icon name="chart"/></span><div><small>Agent 累计调用</small><strong>{{monitor?Object.values(monitor.agent_stats||{}).reduce((n,s)=>n+(s.total||0),0):'—'}}</strong></div></div><div><span class="metric-icon violet"><Icon name="bolt"/></span><div><small>Agent 实例</small><strong>{{monitor?Object.keys(monitor.agent_stats||{}).length:'—'}}</strong></div></div><div><span class="metric-icon amber"><Icon name="shield"/></span><div><small>当前告警</small><strong>{{monitor?.active_alerts?.length??'—'}}</strong></div></div><p>更新于 {{updated||'尚未读取'}}<br/><small>手动刷新获取最新状态</small></p></div>
    <section class="card"><div class="card-heading"><h2>Agent 执行表现</h2><span class="tag">运行时指标</span></div><div class="table-scroll"><table><thead><tr><th>Agent</th><th>调用数</th><th>执行成功率</th><th>平均耗时</th><th>路由评分</th></tr></thead><tbody><tr v-for="(s,n) in monitor?.agent_stats" :key="n"><td><strong>{{n}}</strong><small class="block muted">{{s.role}}</small></td><td>{{s.total}}</td><td>{{percent(s.success_rate)}}</td><td>{{score((s.avg_ms||0)/1000)}} s</td><td>{{score(s.routing_score)}}</td></tr></tbody></table></div><p class="footnote">执行成功率反映调用状态；回答是否正确需要评测和人工核验。耗时为 Agent 累计平均值。</p></section>
    <div class="two-col section-gap"><section class="card"><h2>工具服务</h2><article v-for="(s,n) in monitor?.tool_stats" :key="n" class="tool-stat"><strong>{{n}}</strong><span class="tag">{{s.circuit_state}}</span><dl><div><dt>调用数</dt><dd>{{s.total}}</dd></div><div><dt>成功率</dt><dd>{{percent(s.success_rate)}}</dd></div><div><dt>平均耗时</dt><dd>{{s.avg_latency_ms}} ms</dd></div></dl></article><p v-if="monitor&&!Object.keys(monitor.tool_stats||{}).length" class="empty-inline">暂无工具统计。</p></section><section class="card"><h2>告警与建议</h2><p v-for="(a,i) in monitor?.active_alerts" :key="i" class="alert-item"><span>{{a.severity}}</span>{{a.message}}</p><p v-if="monitor&&!monitor.active_alerts?.length" class="empty-inline">当前没有活跃告警。</p><article v-for="(s,i) in monitor?.suggestions" :key="'s'+i" class="suggestion"><strong>{{s.title}}</strong><p>{{s.action}}</p></article></section></div>
   </template>
   <template v-if="view==='evaluation'">
    <section class="card">
     <div class="card-heading">
      <div>
       <h2>评测用例</h2>
       <p v-if="evalStats" class="muted">{{evalStats.labelCount}} 类意图 · {{evalStats.intentCount}} 条样本 · {{evalStats.dialogCount}} 个对话场景 / {{evalStats.replyCount}} 轮回复</p>
       <p v-else class="muted">请检查下方 JSON 的格式。</p>
      </div>
      <label class="button subtle file-label"><Icon name="upload" :size="16"/>载入历史报告<input type="file" accept=".json" :disabled="busy.eval" @change="importReport"/></label>
     </div>
     <details class="eval-editor">
      <summary>查看或编辑请求 JSON</summary>
      <textarea v-model="evalBody" :disabled="busy.eval" rows="15" aria-label="评测请求 JSON" spellcheck="false"></textarea>
     </details>
     <div class="eval-actions">
      <p v-if="judgeUnavailable">配置服务端模型可运行对话评分。清空 dialog_cases 可仅测试意图。</p>
      <p v-else-if="evalStats?.replyCount">对话评分消耗模型额度。分批运行时请保持页面打开。</p>
      <button class="button primary" :disabled="busy.eval||busy.import||!ready||!evalStats||judgeUnavailable" @click="evaluate">
       <span v-if="busy.eval" class="loader"></span><Icon v-else name="flask" :size="17"/>{{busy.eval?'评测进行中':'运行评测'}}
      </button>
     </div>
     <p v-if="evalProgress" class="footnote" role="status">已完成 {{evalProgress.completed}} / {{evalProgress.total}} 批{{busy.eval?' · 当前：'+evalProgress.label:''}}</p>
     <p v-if="errors.eval||errors.import" class="error" role="alert">{{errors.eval||errors.import}}</p>
    </section>
    <template v-if="report">
     <div class="report-heading"><h2>评测报告<span class="tag">{{report.complete===false?'部分结果 · 未完成':imported?'载入的历史报告':'本次运行'}}</span></h2><button class="button subtle" @click="downloadJson('neurol-evaluation.json',report)"><Icon name="download" :size="16"/>导出 JSON</button></div>
     <p v-if="report.complete===false" class="error" role="alert">本轮评测尚未完成，以下仅为已完成批次，不能当作全量测试结论。</p>
     <div class="eval-metrics"><article><span>意图准确率</span><strong>{{percent(intent?.scores?.accuracy)}}</strong><small>{{intent?.metadata?.correct??'—'}} / {{intent?.metadata?.total??'—'}} 条意图</small></article><article><span>Macro-F1</span><strong>{{score(intent?.scores?.macro_f1)}}</strong><small>按本轮出现的标签计算</small></article><article><span>结果项通过率</span><strong>{{percent(report.pass_rate)}}</strong><small>{{report.passed??'—'}} / {{report.total??'—'}} 个结果项</small></article><article :class="{failed:failures}"><span>Judge 失败</span><strong>{{failures}}<small> / {{dialogs.length}}</small></strong><small>失败项不计入下方均值</small></article></div>
     <div class="two-col"><section class="card"><h2>有效对话评分</h2><div v-for="s in means" :key="s.key" class="score-row"><span>{{s.label}}</span><div class="progress-track"><i :style="{width:Math.max(0,Math.min(1,s.value??0))*100+'%'}"></i></div><strong>{{score(s.value)}}</strong></div><p class="footnote">历史报告中 Judge 失败产生的 0.5 占位分也会剔除。此处为模型评分，不等于独立事实正确率。</p></section><section class="card"><h2>建议与回归提醒</h2><p v-if="imported&&failures" class="footnote">以下为原报告附带的建议；旧版占位分可能影响其结论，请优先修复 Judge 并重新评测。</p><p v-for="(r,i) in report.recommendations" :key="i" class="suggestion">{{r}}</p><p v-for="(r,i) in report.regressions" :key="'r'+i" class="alert-item">{{r}}</p></section></div>
     <section v-if="intent" class="card section-gap"><h2>逐条意图结果</h2><div class="table-scroll"><table><thead><tr><th>输入</th><th>标准意图</th><th>预测</th><th>状态</th></tr></thead><tbody><tr v-for="(c,i) in intent.metadata?.cases" :key="i"><td>{{c.message}}<small v-if="c.reasoning==='LLM 失败'" class="block muted">含 LLM 失败标记 / 兜底结果</small></td><td>{{c.expected}}</td><td>{{c.predicted}}</td><td><span :class="['tag',c.expected===c.predicted?'green':'red']">{{c.expected===c.predicted?'命中':'未命中'}}</span></td></tr></tbody></table></div></section>
     <section class="card section-gap"><h2>逐条回答与诊断</h2><details v-for="r in dialogs" :key="r.test_id" class="dialog-result"><summary><strong>{{r.metadata?.question||r.test_id}}</strong><span :class="['tag',r.metadata?.judge_failed?'red':r.passed?'green':'amber']">{{r.metadata?.judge_failed?'评分失败':r.passed?'通过':'未通过'}}</span></summary><MessageText :text="r.metadata?.response||'空回复'"/><p v-if="r.metadata?.judge_failed" class="error">{{r.metadata.judge_error||'Judge 未返回有效评分'}}</p><p v-else class="muted">综合评分 {{score(r.scores?.overall)}} · {{r.metadata?.agent_type}}</p><details v-if="r.metadata?.judge_diagnostics?.length"><summary>Judge 诊断详情</summary><pre>{{JSON.stringify(r.metadata.judge_diagnostics,null,2)}}</pre></details></details></section>
    </template>
    <div v-else-if="!busy.eval" class="empty-report"><span class="metric-icon violet"><Icon name="flask" :size="28"/></span><p>运行用例或载入 JSON 报告，查看分类与回答评分。</p></div>
   </template>
  </div>
 </div>
</div>
</template>
