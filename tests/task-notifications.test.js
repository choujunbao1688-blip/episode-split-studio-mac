'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const {createJobTracker,notificationText,shouldNotify}=require('../task-notifications');

test('notifies every terminal task once, including fast consecutive tasks',()=>{
 const observed=[],tracker=createJobTracker(job=>observed.push(job.id));
 tracker.observe({id:'a',kind:'export',status:'running'});
 tracker.observe({id:'a',kind:'export',status:'done'});
 tracker.observe({id:'a',kind:'export',status:'done'});
 tracker.observe({id:'b',kind:'export-srt',status:'done'});
 assert.deepEqual(observed,['a','b']);
});
test('covers analysis, sample, tail, clean export and SRT terminal states',()=>{
 const observed=[],tracker=createJobTracker(job=>observed.push(job.id));
 for(const [id,kind,status] of [
  ['1','plan','done'],['2','sample','error'],['3','tail','cancelled'],
  ['4','export','done'],['5','export-clean','interrupted'],['6','export-srt','done']
 ])tracker.observe({id,kind,status});
 assert.deepEqual(observed,['1','2','3','4','5','6']);
});
test('all scope includes each task; off suppresses notifications',()=>{
 const job={kind:'plan',status:'done',result:{count:43}};
 assert.equal(shouldNotify('all',job),true);
 assert.equal(shouldNotify('off',job),false);
 assert.equal(shouldNotify('all',{kind:'export-clean',status:'error'}),true);
 assert.equal(shouldNotify('all',{kind:'sample',status:'running'}),false);
 assert.match(notificationText(job).body,/43 集/);
 assert.match(notificationText({kind:'export-clean',status:'done',result:{files:12}}).title,/纯净版/);
 assert.match(notificationText({kind:'sample',status:'interrupted'}).title,/中断/);
 assert.match(notificationText({kind:'export-srt',status:'error',error:'NAS 连接中断'}).body,/NAS 连接中断/);
});
