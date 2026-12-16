'use strict';
const {app,BrowserWindow,dialog,ipcMain,shell,Notification}=require('electron');
const {createJobTracker,notificationText,shouldNotify}=require('./task-notifications');
const path=require('path');
const fs=require('fs');
const net=require('net');
const {spawn}=require('child_process');
const selfTest=process.argv.includes('--self-test');
let server=null,window=null,serverConfig=null,jobTimer=null,checkingJob=false,lastEventSeq=0;
const activeNotifications=new Set();
const notificationModes=new Set(['all','off']);
let notificationMode='all';
const tracker=createJobTracker(job=>{if(shouldNotify(notificationMode,job))showTaskNotification(job)});
function preferencePath(){return path.join(app.getPath('userData'),'notification-settings.json')}
function loadNotificationMode(){
 try{
  const value=JSON.parse(fs.readFileSync(preferencePath(),'utf8')).mode;
  // beta.7 used "exports" as its default; upgrade it to the new all-task scope.
  return value==='off'?'off':'all';
 }catch{return 'all'}
}
function saveNotificationMode(mode){
 if(!notificationModes.has(mode))throw new Error('通知选项无效。');
 const file=preferencePath(),temp=file+'.tmp';fs.mkdirSync(path.dirname(file),{recursive:true});
 try{fs.writeFileSync(temp,JSON.stringify({mode}),'utf8');fs.renameSync(temp,file)}finally{try{fs.unlinkSync(temp)}catch{}}
 notificationMode=mode;return {mode,supported:Notification.isSupported()};
}
function focusJob(kind){
 const step=['plan','cover-tail'].includes(kind)?2:['export','export-clean','export-srt'].includes(kind)?4:3;
 if(!window)createWindow(serverConfig.token,serverConfig.port);
 if(window.isMinimized())window.restore();window.show();window.focus();
 if(window.webContents.isLoading())window.webContents.once('did-finish-load',()=>window?.webContents.send('open-task',step));
 else window.webContents.send('open-task',step);
}
function showTaskNotification(job){
 if(!Notification.isSupported())return false;
 const details=notificationText(job),notice=new Notification({...details,silent:false});
 activeNotifications.add(notice);
 notice.once('close',()=>activeNotifications.delete(notice));
 notice.on('click',()=>focusJob(job.kind));
 notice.on('failed',(_event,error)=>{activeNotifications.delete(notice);console.error('系统通知失败：',error)});
 notice.show();return true;
}
ipcMain.handle('notify-count-match',(_event,count,nonce)=>{
 if(!Number.isSafeInteger(count)||count<1||count>10000||!/^\w{8,80}$/.test(nonce))throw new Error('确认信息无效。');
 if(!Notification.isSupported())return false;
 const notice=new Notification({
  title:'拆集工作台 · 确认处理模式',
  body:`原集与目标均为 ${count} 集。是否按原集一对一处理，跳过剧情拆点？封面、片尾和字幕可自选。`,
  actions:[{type:'button',text:'一对一保留原集'}],
  silent:false
 });
 activeNotifications.add(notice);
 notice.once('close',()=>activeNotifications.delete(notice));
 notice.on('click',()=>{focusJob('plan');window?.webContents.send('count-match-open',nonce)});
 notice.on('action',(_event,index)=>{
  focusJob('plan');
  if(index===0)window?.webContents.send('count-match-accept',nonce);
 });
 notice.on('failed',(_event,error)=>{activeNotifications.delete(notice);console.error('模式确认通知失败：',error)});
 notice.show();return true;
});
async function pollJob(){
 if(checkingJob||!serverConfig||app.isQuitting)return;
 checkingJob=true;
 try{const {token,port}=serverConfig;
  const response=await fetch(`http://127.0.0.1:${port}/job-events?after=${lastEventSeq}`,{headers:{'X-Studio-Token':token},signal:AbortSignal.timeout(3000)});
  if(response.ok){
   const data=await response.json();
   for(const event of data.events||[]){tracker.observe(event);lastEventSeq=Math.max(lastEventSeq,event.seq)}
  }
 }catch(error){console.error('任务状态暂不可读：',error.message)}finally{checkingJob=false}
}
function startJobMonitor(){if(jobTimer)clearInterval(jobTimer);void pollJob();jobTimer=setInterval(()=>void pollJob(),1200)}

function freePort(){return new Promise((resolve,reject)=>{const s=net.createServer();s.once('error',reject);s.listen(0,'127.0.0.1',()=>{let port=s.address().port;s.close(()=>resolve(port))})})}
function binary(name){return app.isPackaged?path.join(process.resourcesPath,name):name==='episode-agent'?path.join(__dirname,'build','agent-dist',name):path.join(__dirname,'build',name)}
function startupError(message){
 if(selfTest){console.error(message);if(server)server.kill('SIGTERM');app.exit(1)}
 else{dialog.showErrorBox('拆集工作台无法启动',message);app.quit()}
}
async function smoke(token,port){
 let error;
 for(let i=0;i<20;i++){
  try{
   const res=await fetch(`http://127.0.0.1:${port}/state`,{headers:{'X-Studio-Token':token},signal:AbortSignal.timeout(1000)});
   if(!res.ok)throw new Error(`HTTP ${res.status}`);
   await res.json();
   console.log('Packaged engine health check passed');
   app.quit();
   return;
  }catch(e){error=e;await new Promise(resolve=>setTimeout(resolve,250))}
 }
 startupError(`打包后的处理引擎未通过本机启动检测：${error?.message||'未知错误'}`);
}
async function launch(){
 const agent=binary('episode-agent'),bin=binary('bin'),model=path.join(binary('models'),'ggml-base.bin');
 if(!fs.existsSync(agent)||!fs.existsSync(path.join(bin,'ffmpeg'))||!fs.existsSync(path.join(bin,'ffprobe'))||!fs.existsSync(path.join(bin,'episode-ocr'))||!fs.existsSync(path.join(bin,'whisper-cli'))||!fs.existsSync(model))return startupError('应用内的视频、文字或语音识别组件不完整，请重新安装。');
 const port=await freePort();
 server=spawn(agent,['--port',String(port)],{env:{...process.env,PATH:bin+path.delimiter+(process.env.PATH||''),EPISODE_WHISPER_MODEL:model,PYTHONUNBUFFERED:'1'},stdio:['ignore','pipe','pipe']});
 let output='',started=false;
 const timer=setTimeout(()=>{if(!started)startupError('视频处理组件启动超时。')},15000);
 server.stdout.on('data',chunk=>{
  output+=chunk.toString();const match=output.match(/连接码：([^\s]+)/);
  if(match&&!started){
   started=true;clearTimeout(timer);serverConfig={token:match[1],port};
   if(selfTest)smoke(match[1],port);else{startJobMonitor();createWindow(match[1],port)}
  }
 });
 server.stderr.on('data',chunk=>{process.stderr.write(chunk)});
 server.on('error',e=>{clearTimeout(timer);startupError(e.message)});
 server.on('exit',(code)=>{if(!app.isQuitting)startupError(`视频处理组件意外退出（${code}）。`)})
}
function createWindow(token,port){
 window=new BrowserWindow({width:1440,height:950,minWidth:980,minHeight:680,title:'拆集工作台',backgroundColor:'#0c1012',webPreferences:{preload:path.join(__dirname,'preload.js'),contextIsolation:true,nodeIntegration:false,sandbox:true}});
 window.loadFile(path.join(__dirname,'web','index.html'),{query:{token,port:String(port),desktop:'1'}});
 window.webContents.setWindowOpenHandler(()=>({action:'deny'}));
 window.on('closed',()=>{window=null});
}
ipcMain.handle('choose-path',async (_event,kind)=>{
 if(!window)return '';
 const choice=kind==='poster'?await dialog.showOpenDialog(window,{title:'选择纯净海报',properties:['openFile'],filters:[{name:'图片',extensions:['png','jpg','jpeg','webp']}]}):kind==='effect-audio'?await dialog.showOpenDialog(window,{title:'选择片尾音效',properties:['openFile'],filters:[{name:'音频',extensions:['mp3','wav','m4a','aac','flac']}]}):kind==='effect-visual'?await dialog.showOpenDialog(window,{title:'选择画面效果素材',properties:['openFile'],filters:[{name:'视频或图片',extensions:['png','webp','mp4','m4v','mov','webm']}]}):await dialog.showOpenDialog(window,{title:kind==='output'?'选择成片导出目录':kind==='srt-output'?'选择 SRT 导出目录':'选择剧集目录',properties:['openDirectory']});
 return choice.canceled?'':choice.filePaths[0];
});
ipcMain.handle('open-history',async (_event,kind,mode,episode)=>{
 if(!serverConfig||!['folder','file'].includes(kind)||!['normal','clean','srt'].includes(mode))throw new Error('历史文件无效。');
 const {token,port}=serverConfig;
 const response=await fetch(`http://127.0.0.1:${port}/history`,{headers:{'X-Studio-Token':token}});
 if(!response.ok)throw new Error('无法读取历史记录。');
 const history=await response.json(),run=history.export?.runs?.[mode];
 if(!run)throw new Error('历史记录已不存在。');
 const target=kind==='folder'?run.folder:run.files.find(item=>item.episode===episode)?.path;
 if(!target||!fs.existsSync(target))throw new Error('原输出文件或目录暂不可用，请检查 NAS。');
 const stat=fs.statSync(target);
 if(kind==='folder'?!stat.isDirectory():!stat.isFile())throw new Error('历史路径类型不符。');
 const error=await shell.openPath(target);
 if(error)throw new Error(error);
 return true;
});
ipcMain.handle('notification-preference',()=>({mode:notificationMode,supported:Notification.isSupported()}));
ipcMain.handle('set-notification-preference',(_event,mode)=>saveNotificationMode(mode));
ipcMain.handle('test-notification',()=>{
 if(!Notification.isSupported())throw new Error('此系统当前不支持应用通知。');
 const notice=new Notification({title:'拆集工作台 · 测试通知',body:'所有任务结束时均会提醒：完成、失败或中断。'});
 activeNotifications.add(notice);
 notice.once('close',()=>activeNotifications.delete(notice));
 notice.on('click',()=>focusJob('export'));notice.on('failed',(_event,error)=>{activeNotifications.delete(notice);console.error('测试通知失败：',error)});
 notice.show();return true;
});
app.on('before-quit',()=>{app.isQuitting=true;if(jobTimer)clearInterval(jobTimer);if(server)server.kill('SIGTERM')});
app.whenReady().then(()=>{notificationMode=loadNotificationMode();return launch()}).catch(e=>startupError(e.message));
app.on('window-all-closed',()=>{if(process.platform!=='darwin')app.quit()});
app.on('activate',()=>{if(BrowserWindow.getAllWindows().length===0&&serverConfig&&!selfTest)createWindow(serverConfig.token,serverConfig.port)});
