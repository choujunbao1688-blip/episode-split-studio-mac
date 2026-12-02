'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const {createJobTracker,notificationText,shouldNotify}=require('../task-notifications');

test('notifies once on completion, including a fast job seen only at terminal state',()=>{
 const observed=[],tracker=createJobTracker(job=>observed.push(job.id));
 tracker.observe({});
 tracker.observe({id:'a',kind:'export',status:'running'});
 tracker.observe({id:'a',kind:'export',status:'done'});
 tracker.observe({id:'a',kind:'export',status:'done'});
 tracker.observe({id:'b',kind:'export-srt',status:'done'});
 assert.deepEqual(observed,['a','b']);
});
test('does not repeat a completed task restored on launch',()=>{
 const observed=[],tracker=createJobTracker(job=>observed.push(job.id));
 tracker.observe({id:'old',status:'done'});
 tracker.observe({id:'old',status:'done'});
 tracker.observe({id:'new',status:'running'});
 tracker.observe({id:'new',status:'error'});
 assert.deepEqual(observed,['new']);
});
test('respects notification range and reports a short Chinese result',()=>{
 const job={kind:'export',status:'done',result:{files:43}};
 assert.equal(shouldNotify('exports',job),true);
 assert.equal(shouldNotify('off',job),false);
 assert.equal(shouldNotify('exports',{kind:'plan',status:'done'}),false);
 assert.match(notificationText(job).body,/43 集/);
 assert.match(notificationText({kind:'export-srt',status:'error',error:'NAS 连接中断'}).body,/NAS 连接中断/);
});
