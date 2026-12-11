const h=React.createElement;
const jobStatus = {
 queued:'排队中', awaiting_local_confirmation:'等待目标设备确认', running:'执行中',
 ok:'成功', denied:'已在设备端拒绝', error:'执行失败', cancelled:'已取消',
 timed_out:'已超时', disconnected:'设备已断线'
};
const jobAction = {code:'运行代码', hostname:'设备名称', system:'系统信息', time:'系统时间', disk:'磁盘使用'};
class App extends React.Component {
 constructor(p){super(p);this.state={signedIn:false,loginAvailable:false,loadingSession:true,loginPending:false,devices:[],jobs:[],device:'',message:'',chatInput:'',chatHistory:[],chatSession:null,chatPending:false,chatError:'',runnerBuilds:null,runnerDevice:{},selectedRunner:'',runnerError:'',loadingRunner:false,downloadingRunner:false,status:'未连接',error:''};}
 componentDidMount() {
  const oldKey = location.pathname==='/' ? 'agent-token' : 'agent-token:'+location.pathname;
  sessionStorage.removeItem(oldKey);
  this.refreshSession();
 }

 componentWillUnmount() {
  clearTimeout(this.retryConnection);
  if (this.ws) {
   this.ws.onclose = null;
   this.ws.close();
  }
 }

 async refreshSession() {
  try {
   const response = await this.request('./api/session');
   const session = await response.json();
   this.setState({signedIn:session.signed_in,loginAvailable:session.login_available,loadingSession:false});
   if (session.signed_in) {
    this.connect();
    if (this.state.runnerBuilds === null) this.loadRunnerBuilds();
   }
  } catch (error) {
   this.setState({loadingSession:false,error:error.message});
  }
 }

 async request(path, opts={}) {
  const response = await fetch(path, {...opts, headers:{'Content-Type':'application/json', ...opts.headers}});
  if (!response.ok) {
   let message = 'HTTP '+response.status;
   try { message = (await response.json()).detail || message; } catch (_) {}
   throw Error(message);
  }
  return response;
 }

 connect() {
  const endpoint = new URL('./ws', location.href);
  endpoint.protocol = location.protocol==='https:' ? 'wss:' : 'ws:';
  const socket = new WebSocket(endpoint);
  this.ws = socket;
  socket.onmessage = event => {
   const snapshot = JSON.parse(event.data);
   this.setState(state=>({...snapshot,
    device:snapshot.devices.some(device=>device.id===state.device&&device.online)?state.device:'',
    status:'已连接'
   }));
  };
  socket.onclose = () => {
   this.setState({status:'正在重新连接'});
   this.retryConnection = setTimeout(()=>this.refreshSession(), 2000);
  };
 }

 async login(event) {
  event.preventDefault();
  if (this.state.loginPending) return;
  const form = event.currentTarget;
  const fields = new FormData(form);
  this.setState({loginPending:true,error:''});
  try {
   await this.request('./auth/login', {method:'POST', body:JSON.stringify({
    username:fields.get('username'), password:fields.get('password')
   })});
   form.reset();
   await this.refreshSession();
  } catch (error) {
   form.elements.password.value = '';
   this.setState({error:error.message});
  } finally {
   this.setState({loginPending:false});
  }
 }

 async logout() {
  try {
   await this.request('./auth/logout', {method:'POST'});
   location.reload();
  } catch (error) {
   this.setState({error:error.message});
  }
 }
 async loadRunnerBuilds() {
  if (this.state.loadingRunner) return;
  this.setState({loadingRunner:true, runnerError:''});
  try {
   const [device, response] = await Promise.all([
    detectRunnerDevice(navigator), this.request('./api/runner-builds', {cache:'no-store'})
   ]);
   const builds = await response.json();
   const recommended = recommendRunnerBuild(device, builds);
   this.setState({
    runnerBuilds:builds, runnerDevice:device,
    selectedRunner:recommended ? runnerBuildKey(recommended) : ''
   });
  } catch (error) {
   this.setState({runnerError:error.message});
  } finally {
   this.setState({loadingRunner:false});
  }
 }

 async download() {
  const {selectedRunner, downloadingRunner} = this.state;
  if (!selectedRunner || downloadingRunner) return;
  this.setState({downloadingRunner:true, runnerError:''});
  try {
   const response = await this.request('./api/download/'+selectedRunner);
   const url = URL.createObjectURL(await response.blob());
   const link = document.createElement('a');
   link.href = url;
   const build = this.state.runnerBuilds.find(item=>runnerBuildKey(item)===selectedRunner);
   link.download = 'runner-'+selectedRunner.replace('/', '-')+'.'+(build?.format||'zip');
   link.click();
   setTimeout(()=>URL.revokeObjectURL(url),1000);
  } catch (error) {
   this.setState({runnerError:error.message});
  } finally {
   this.setState({downloadingRunner:false});
  }
 }

 renderRunnerDownload() {
  const {runnerBuilds, runnerDevice, selectedRunner, runnerError, loadingRunner, downloadingRunner} = this.state;
  const recommended = recommendRunnerBuild(runnerDevice, runnerBuilds || []);
  const selected = runnerBuilds?.find(build=>runnerBuildKey(build)===selectedRunner);
  const detectedOS = runnerPlatformNames[runnerDevice.platform];
  const isMac = runnerDevice.platform==='darwin';
  const deviceLabel = detectedOS && (runnerDevice.version ? detectedOS+' '+runnerDevice.version : detectedOS);
  const macBuilds = (runnerBuilds || []).filter(build=>build.platform==='darwin');
  const macTooOld = isMac && macBuilds.length && macBuilds.every(build=>!runnerMeetsMinimum(runnerDevice, build));
  let guidance;
  if (runnerDevice.unsupported) {
   guidance = '当前设备不支持运行 Runner。若要给另一台电脑下载，请选择它的系统和芯片。';
  } else if (macTooOld) {
   guidance = '当前 '+deviceLabel+' 低于可下载 Mac 版的系统要求。';
  } else if (recommended) {
   guidance = '推荐 '+runnerBuildLabel(recommended)+(runnerDevice.version ? '。当前 '+deviceLabel : '')+'。';
  } else if (isMac && !runnerDevice.arch) {
   guidance = '检测到 Mac。浏览器未提供芯片类型，请在苹果菜单 → 关于本机查看「芯片」或「处理器」，再选择 Apple 芯片或 Intel 芯片。';
  } else if (detectedOS && runnerDevice.arch) {
   guidance = '服务器暂未提供适合当前 '+deviceLabel+' 设备的 Runner。';
  } else {
   guidance = (detectedOS ? '检测到 '+detectedOS+'，浏览器未提供芯片类型。' : '')+'请选择目标设备的系统和芯片。';
  }

  return h('section', null, h('h2', null, '添加设备'),
   !runnerBuilds ? (loadingRunner
    ? h('p', {role:'status'}, '正在查找可下载的 Runner…')
    : h('button', {type:'button', onClick:()=>this.loadRunnerBuilds()}, '重新加载下载列表'))
    : runnerBuilds.length ? h('div', null,
     h('p', null, guidance),
     h('div', {className:'row'},
      h('select', {'aria-label':'Runner 版本', value:selectedRunner, disabled:downloadingRunner,
       onChange:event=>this.setState({selectedRunner:event.target.value,runnerError:''})},
       h('option', {value:''}, '选择要下载的版本'),
       ...runnerBuilds.map(build=>h('option', {key:runnerBuildKey(build),value:runnerBuildKey(build)},
        runnerBuildLabel(build)))),
      h('button', {type:'button', disabled:!selected||downloadingRunner, onClick:()=>this.download()},
       downloadingRunner?'正在下载…':'下载 Runner')),
     selected && (selected.format==='dmg'
      ? h('p',null,'打开 DMG，把 Personal Agent Runner 拖到「应用程序」，然后双击启动。')
      : h('code', null, selected.platform==='windows' ? '.\\runner.exe' : 'chmod +x runner && ./runner')))
    : h('p', null, '服务器暂未提供 Runner 下载。'),
   runnerError && h('p', {className:'error',role:'alert'},runnerError));
 }

 async task(e){e.preventDefault();try{await this.request('./api/task',{method:'POST',body:JSON.stringify({device_id:this.diagnosticDevice(),message:this.state.message})});this.setState({message:'',error:''});}catch(e){this.setState({error:e.message});}}
 async cancelJob(id) {
  try {
   await this.request('./api/jobs/'+encodeURIComponent(id)+'/cancel', {method:'POST'});
  } catch (error) {
   this.setState({error:error.message});
  }
 }

 async sendChat(event) {
  event.preventDefault();
  const message = this.state.chatInput.trim();
  if (!message || this.state.chatPending) return;
  this.setState({chatPending:true, chatError:''});
  try {
   const response = await this.request('./api/chat', {
    method:'POST',
    body:JSON.stringify({message, session_id:this.state.chatSession})
   });
   const {session_id, reply} = await response.json();
   this.setState(state => ({
    chatSession:session_id, chatInput:'',
    chatHistory:[...state.chatHistory, {message, reply}]
   }));
  } catch (error) {
   this.setState({chatError:error.message});
  } finally {
   this.setState({chatPending:false});
  }
 }

 renderChat() {
  const {chatHistory, chatInput, chatPending, chatError, status} = this.state;
  return h('section', null,
   h('h2', null, '对话'),
   h('div', {role:'log', 'aria-label':'对话记录'}, ...chatHistory.map(({message, reply}, index) =>
    h('article', {key:index},
     h('strong', null, '你'), h('p', {className:'chat-text'}, message),
     h('strong', null, 'Agent'), h('p', {className:'chat-text'}, reply)))),
   h('form', {className:'row', onSubmit:event=>this.sendChat(event)},
    h('input', {'aria-label':'对话消息', placeholder:'输入消息', value:chatInput, maxLength:4000,
     disabled:chatPending, onChange:event=>this.setState({chatInput:event.target.value})}),
    h('button', {type:'submit', disabled:status!=='已连接'||chatPending||!chatInput.trim()},
     chatPending?'等待回复（设备操作请在 Runner 终端确认）…':'发送消息'),
    h('button', {type:'button', disabled:chatPending||!chatHistory.length,
     onClick:()=>this.setState({chatHistory:[], chatSession:null, chatInput:'', chatError:''})}, '新会话')),
   chatError && h('p', {className:'error', role:'alert'}, chatError));
 }
 diagnosticDevice() {
  const online = this.state.devices.filter(device=>device.online);
  return this.state.device || (online.length===1 ? online[0].id : '');
 }

 renderJobs() {
  const {devices, jobs} = this.state;
  if (!jobs.length) return null;
  return h('section', {'aria-label':'任务进度'},
   h('h2', null, '任务进度'),
   h('div', {role:'log', 'aria-label':'任务状态'}, ...jobs.slice().reverse().map(job=>{
    const device = devices.find(item=>item.id===job.device_id);
    const cancellable = device && device.transport==='websocket' &&
     ['queued','awaiting_local_confirmation','running'].includes(job.status);
    return h('article', {key:job.id},
     h('strong', null, (jobAction[job.action]||job.action)+' · '+(jobStatus[job.status]||job.status)),
     h('p', {className:'job-target'}, '目标设备：'+(device ? device.name+'（'+device.os+' / '+device.arch+'）' : job.device_id)),
     job.status==='denied'
      ? h('p', null, '本次操作未执行，没有诊断结果。')
      : job.output && h('pre', null, job.output),
     cancellable && h('button', {type:'button', onClick:()=>this.cancelJob(job.id)}, '取消任务'));
   })));
 }

 render(){
  const s=this.state;
  if (!s.signedIn) {
   return h('main', null, h('h1', null,'Personal Agent'),
    s.loadingSession ? h('p',null,'正在检查登录状态…') :
     s.loginAvailable ? h('form',{className:'row',method:'post',onSubmit:event=>this.login(event)},
      h('input', {name:'username','aria-label':'用户名',placeholder:'用户名',autoComplete:'username',
       maxLength:128,required:true}),
      h('input', {name:'password','aria-label':'密码',placeholder:'密码',type:'password',
       autoComplete:'current-password',maxLength:512,required:true}),
      h('button', {type:'submit',disabled:s.loginPending},s.loginPending?'登录中…':'登录')) :
      h('p',null,'网页登录尚未配置'),
    s.error && h('p',{className:'error',role:'alert'},s.error));
  }
  const selectedDevice=this.diagnosticDevice();
  return h('main',null,h('header',null,h('div',null,h('small',null,'PERSONAL AGENT / LAB'),h('h1',null,'一个 Agent，多个设备')),h('div',null,h('span',{className:'status'},s.status),
   s.loginAvailable&&h('button',{type:'button',onClick:()=>this.logout()},'退出登录'))),this.renderChat(),this.renderJobs(),this.renderRunnerDownload(),h('section',null,h('h2',null,'设备'),s.devices.length?h('div',null,...s.devices.map(d=>h('div',{className:'device',key:d.id},h('div',null,h('strong',null,d.name),h('small',null,d.os+' / '+d.arch+(d.code_mode==='workspace'?' · 当前工作区':d.code_mode==='full_review'?(d.code_auto_approve?' · 完全访问，自动执行':' · 完全访问，需确认'):''))),h('span',{className:d.online?'online':'offline'},d.online?'在线':'离线')))):h('p',null,'尚无设备，运行 Runner 后自动出现。')),h('section',null,h('h2',null,'设备诊断'),h('p',null,'可读取设备名称、系统版本、系统时间和磁盘情况。旧版 Runner 可能要求本地确认。'),h('form',{onSubmit:e=>this.task(e)},h('select',{'aria-label':'诊断目标设备',value:selectedDevice,onChange:e=>this.setState({device:e.target.value})},h('option',{value:''},'选择在线设备'),...s.devices.filter(d=>d.online).map(d=>h('option',{value:d.id,key:d.id},d.name))),h('div',{className:'row'},h('input',{value:s.message,placeholder:'查看磁盘使用情况',onChange:e=>this.setState({message:e.target.value})}),h('button',{disabled:!selectedDevice||!s.message.trim(),type:'submit'},'发送'))),s.error&&h('p',{className:'error',role:'alert'},s.error)));}
}
ReactDOM.render(h(App),document.getElementById('root'));
