const closeButton = `<button aria-label="关闭" id="close" type="button" class="semi-button semi-button-tertiary semi-button-size-small semi-button-borderless semi-modal-close semi-button-with-icon semi-button-with-icon-only"><span class="semi-button-content"><span class="semi-icon semi-icon-default semi-icon-close"><svg viewBox="0 0 24 24" width="1em" height="1em" fill="none" aria-hidden="true"><path d="M5.25 5.25 18.75 18.75M18.75 5.25 5.25 18.75" stroke="currentColor" stroke-width="3" stroke-linecap="round"/></svg></span></span></button>`;
function skillDialog(title,html){
  const d=document.createElement('dialog');
  d.className='cf-skills coz-bg-plus coz-fg-primary';
  if(!document.getElementById('cf-dialog-base')){
    const style=document.createElement('style');
    style.id='cf-dialog-base';
    style.textContent=`
  .cf-skills #close{display:flex;align-items:center;justify-content:center;width:26px;height:26px;background:transparent;border:none;border-radius:7px;color:inherit;cursor:pointer}
  .cf-skills #close:hover{background:var(--coz-mg-primary,#eeeef8)}
  .cf-skills{border:0;border-radius:16px;padding:24px;width:min(480px,90vw);max-height:85vh;box-shadow:0 16px 64px #13133033;font-size:14px}
  .cf-skills::backdrop{background:#1313304d}
  .cf-skills header,.cf-skills section,.cf-skills footer{display:flex;gap:10px;align-items:center;margin-bottom:14px}
  .cf-skills header{font-size:18px;font-weight:600;justify-content:space-between}
  .cf-skills footer{justify-content:flex-end;margin:12px 0 0}
  :where(.cf-skills:not(.cf-project-picker)) button:where(:not(#close)){background:transparent;border:0;color:inherit;border-radius:7px;cursor:pointer;padding:5px 9px}
  :where(.cf-skills:not(.cf-project-picker)) button:where(:not(#close)):hover{background:var(--coz-mg-primary,#eeeef8)}
  .cf-skills button.brand{background:var(--coz-mg-hglt-plus,#5149ef);color:white}
  :where(.cf-skills:not(.cf-project-picker)) input:where(:not([type=file]):not([type=radio]):not([type=checkbox])),.cf-skills textarea{min-width:0;flex:1;background:transparent;color:inherit;border:1px solid #9999b54d;padding:9px;border-radius:8px;font:inherit}
  .cf-skills textarea{width:100%;resize:vertical;margin-top:6px}
  .cf-skills img{border-radius:7px}
  .cf-skills small{display:block;opacity:.72;overflow-wrap:anywhere}
  .cf-skills [role=alert]{color:#d44343}
    `;
    document.head.append(style);
  }
  d.innerHTML=`<header>${title}${closeButton}</header>${html}<div role="alert"></div>`;
  document.body.append(d);
  d.querySelector('#close').onclick=()=>d.close();
  d.onclose=()=>d.remove();
  d.showModal();
  return d;
}
