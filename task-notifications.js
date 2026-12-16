'use strict';

const TERMINAL_STATES=new Set(['done','error','cancelled','interrupted']);

function createJobTracker(onFinished){
 const seen=new Set();
 return {
  observe(job){
   if(!job?.id||!TERMINAL_STATES.has(job.status)||seen.has(job.id))return;
   seen.add(job.id);
   if(seen.size>512)seen.delete(seen.values().next().value);
   onFinished(job);
  }
 };
}

function shouldNotify(mode,job){
 return mode!=='off'&&Boolean(job&&TERMINAL_STATES.has(job.status));
}

function notificationText(job){
 const names={plan:'剧情分析拆点','cover-tail':'一对一方案',sample:'样片生成',tail:'片尾预览',
              export:'成片导出','export-clean':'纯净版成片导出','export-srt':'SRT 导出'};
 const name=names[job.kind]||'处理任务';
 if(job.status==='error')return {title:`拆集工作台 · ${name}失败`,
  body:`请返回工作台查看：${String(job.error||'未知错误').slice(0,48)}`};
 if(job.status==='interrupted'||job.status==='cancelled')
  return {title:`拆集工作台 · ${name}${job.status==='interrupted'?'中断':'取消'}`,
   body:'任务已结束，请返回工作台检查进度和已生成文件。'};
 if(job.kind==='plan')return {title:'拆集工作台 · 切点分析完成',
  body:`规划 ${Number(job.result?.count)||0} 集，请复核切点和编号。`};
 if(job.kind==='cover-tail')return {title:'拆集工作台 · 一对一方案完成',
  body:`一对一规划 ${Number(job.result?.count)||0} 集，未运行剧情拆点。请核对集号并选择导出项目。`};
 if(job.kind==='export'||job.kind==='export-clean')return {title:`拆集工作台 · ${name}完成`,
  body:`已处理 ${Number(job.result?.files)||0} 集 MP4${job.result?.srtFolder?' 与 SRT':''}，点此查看最近记录。`};
 if(job.kind==='export-srt')return {title:'拆集工作台 · SRT 导出完成',
  body:`已处理 ${Number(job.result?.files)||0} 集字幕，点此查看最近记录。`};
 return {title:`拆集工作台 · ${name}完成`,body:'点此返回工作台查看结果。'};
}

module.exports={createJobTracker,notificationText,shouldNotify};
