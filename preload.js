'use strict';
const {contextBridge,ipcRenderer}=require('electron');
contextBridge.exposeInMainWorld('desktop',{
 pick:(kind)=>ipcRenderer.invoke('choose-path',kind),
 openHistory:(kind,mode,episode)=>ipcRenderer.invoke('open-history',kind,mode,episode),
 notificationPreference:()=>ipcRenderer.invoke('notification-preference'),
 setNotificationPreference:(mode)=>ipcRenderer.invoke('set-notification-preference',mode),
 testNotification:()=>ipcRenderer.invoke('test-notification'),
 onTaskOpen:(callback)=>ipcRenderer.on('open-task',(_event,step)=>callback(step))
});
