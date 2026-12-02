'use strict';

const EXPORT_KINDS=new Set(['export','export-srt']);

function createJobTracker(onFinished){
 let initialized=false,lastTerminalId=null;
 return {
  observe(job){
   if(!initialized){
    initialized=true;
    // A completed job restored on launch is old news, not a new alert.
    if(job?.id&&job.status!=='running')lastTerminalId=job.id;
    return;
   }
   if(!job?.id||!['done','error'].includes(job.status)||job.id===lastTerminalId)return;
   lastTerminalId=job.id;
   onFinished(job);
  }
 };
}

function shouldNotify(mode,job){
 if(mode==='off')return false;
 if(!job||!['done','error'].includes(job.status))return false;
 return mode==='all'||mode==='exports'&&EXPORT_KINDS.has(job.kind);
}

function notificationText(job){
 const names={plan:'拆点分析',sample:'样片生成',tail:'片尾预览',export:'成片导出','export-srt':'SRT 导出'};
 const name=names[job.kind]||'处理任务';
 if(job.status==='error')return {title:`拆集工作台 · ${name}失败`,
  body:`请返回工作台查看：${String(job.error||'未知错误').slice(0,48)}`};
 if(job.kind==='plan')return {title:'拆集工作台 · 切点分析完成',
  body:`规划 ${Number(job.result?.count)||0} 集，请复核切点和编号。`};
 if(job.kind==='export')return {title:'拆集工作台 · 成片导出完成',
  body:`已处理 ${Number(job.result?.files)||0} 集 MP4，点此查看最近记录。`};
 if(job.kind==='export-srt')return {title:'拆集工作台 · SRT 导出完成',
  body:`已处理 ${Number(job.result?.files)||0} 集字幕，点此查看最近记录。`};
 return {title:`拆集工作台 · ${name}完成`,body:'点此返回工作台查看结果。'};
}

module.exports={createJobTracker,notificationText,shouldNotify};
