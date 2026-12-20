// Only manipulate panorama windows created for this editor.
const modes = new Set(["left", "right", "max", "last", "other"]);
async function position(tab, mode) {
  const {previewId} = await chrome.storage.session.get("previewId");
  let win = Number.isInteger(previewId)
    ? await chrome.windows.get(previewId, {populate:true}).catch(()=>null) : null;
  if (win && (win.incognito!==tab.incognito || win.tabs.length!==1)) win=null;
  if (win && win.id!==tab.windowId) {
    const old=win.tabs[0];
    await chrome.tabs.move(tab.id,{windowId:win.id,index:-1});
    // Leave previous tabs intact. User may have navigated away.
  } else if (!win) {
    const tabs=await chrome.tabs.query({windowId:tab.windowId});
    win=tabs.length===1 && tabs[0].id===tab.id
      ? await chrome.windows.get(tab.windowId)
      : await chrome.windows.create({tabId:tab.id});
  }
  await chrome.storage.session.set({previewId:win.id});
  const displays=await chrome.system.display.getInfo().catch(()=>[]);
  const primary=displays.find(d=>d.isPrimary) || displays[0];
  const target=(mode==="other" && displays.find(d=>!d.isPrimary && d.isEnabled!==false)) || primary;
  const {lastBounds}=await chrome.storage.local.get("lastBounds");
  let bounds=null;
  if (target) {
    const area=target.workArea;
    const inset=7;
    const width=Math.ceil(area.width/2);
    if (mode==="left" || mode==="right") {
      bounds={left:area.left+(mode==="left"?0:area.width-width)-inset,top:area.top,
              width:width+2*inset,height:area.height+inset};
    } else if (mode==="last" && lastBounds && displays.some(({workArea:a})=>
        lastBounds.left+35>=a.left && lastBounds.left+35<a.left+a.width &&
        lastBounds.top+15>=a.top && lastBounds.top+15<a.top+a.height)) bounds=lastBounds;
    else bounds={left:area.left+25,top:area.top+25,width:area.width-50,height:area.height-50};
  }
  if (win.state!=="normal") await chrome.windows.update(win.id,{state:"normal"});
  if (bounds) await chrome.windows.update(win.id,{...bounds,focused:true});
  if (mode==="other" || mode==="max" || (mode==="last" && bounds!==lastBounds))
    await chrome.windows.update(win.id,{state:"maximized",focused:true});
  await chrome.tabs.update(tab.id,{active:true});
}
chrome.windows.onBoundsChanged.addListener(async win=>{
  if (win.state!=="normal" || win.incognito) return;
  const {previewId}=await chrome.storage.session.get("previewId");
  if (previewId!==win.id) return;
  const {left,top,width,height}=win;
  await chrome.storage.local.set({lastBounds:{left,top,width,height}});
});
let pending=Promise.resolve();
chrome.runtime.onMessage.addListener((message,sender,reply)=>{
  if (!sender.tab || sender.frameId!==0 || !modes.has(message.mode)) return;
  pending=pending.then(()=>position(sender.tab,message.mode)).then(()=>reply(true),()=>reply(false));
  return true;
});
