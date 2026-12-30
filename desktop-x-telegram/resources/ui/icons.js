/* Viral Scanner / icons: extracted ownership module.
 * Behavior and markup preserved from the V6.2.5 baseline.
 * Dependencies are explicitly provided by the application composition root.
 */
(function(root){
'use strict';
function create({$}){
const UI_ICON_PATHS={
  dashboard:'<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',
  current:'<rect x="3" y="4" width="18" height="17" rx="2"/><path d="M8 2v4M16 2v4M3 10h18M8 15h3M8 18h7"/>',
  archive:'<rect x="3" y="4" width="18" height="4" rx="1"/><path d="M5 8v12h14V8M10 13h4"/>',
  profiles:'<circle cx="9" cy="8" r="3"/><path d="M3 20v-2a6 6 0 0 1 12 0v2M17 6a3 3 0 0 1 0 6M17 15a5 5 0 0 1 4 5"/>',
  settings:'<circle cx="12" cy="12" r="3"/><path d="M12 2v2m0 16v2M4.9 4.9l1.4 1.4m11.4 11.4 1.4 1.4M2 12h2m16 0h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/><circle cx="12" cy="12" r="9"/>',
  diagnostics:'<path d="M4 20V10M10 20V4M16 20v-8M22 20V7M2 20h21"/>',
  about:'<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 7h.01"/>',
  play:'<path d="m8 5 11 7-11 7z"/>',refresh:'<path d="M20 11a8 8 0 0 0-14-5L3 9M3 4v5h5M4 13a8 8 0 0 0 14 5l3-3m0 5v-5h-5"/>',
  download:'<path d="M12 3v12m-4-4 4 4 4-4M4 17v4h16v-4"/>',
  file:'<path d="M6 3h9l4 4v14H6z"/><path d="M15 3v5h4M9 15h7M9 18h5"/>',
  columns:'<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M11 4v16M3 10h18"/>',
  search:'<circle cx="11" cy="11" r="7"/><path d="m16 16 5 5"/>',
  'chevron-left':'<path d="m15 18-6-6 6-6"/>','chevron-right':'<path d="m9 18 6-6-6-6"/>',
  'panel-left':'<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16"/>',
  'sliders':'<path d="M4 7h16M4 17h16"/><circle cx="9" cy="7" r="2"/><circle cx="16" cy="17" r="2"/>',
  check:'<path d="m5 12 4 4L19 6"/>', x:'<path d="M18 6 6 18M6 6l12 12"/>',
  'send':'<path d="M22 2 11 13"/><path d="m22 2-7 20-4-9-9-4z"/>',
  'more-horizontal':'<circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/>',
  'thumb-up':'<path d="M7 10v11H3V10h4zm0 0 5-7 1 1v6h6a2 2 0 0 1 2 2l-2 8H7"/>',
  'thumb-down':'<path d="M7 14V3H3v11h4zm0 0 5 7 1-1v-6h6a2 2 0 0 0 2-2l-2-8H7"/>',
  eye:'<path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7-10-7-10-7z"/><circle cx="12" cy="12" r="3"/>',
  external:'<path d="M13 5h6v6M19 5l-9 9"/><path d="M19 14v5H5V5h7"/>',
  clock:'<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  activity:'<path d="M2 12h5l3-7 4 14 3-7h5"/>',
  layers:'<path d="m12 3 10 6-10 6L2 9l10-6zM2 14l10 6 10-6"/>'
};

function uiIcon(name){return `<svg class="ui-icon" viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${UI_ICON_PATHS[name]||UI_ICON_PATHS.about}</svg>`;}

function installUiIcons(){
  document.querySelectorAll('[data-ui-icon]').forEach(el=>{el.innerHTML=uiIcon(el.dataset.uiIcon);});
  document.querySelectorAll('.nav-item[data-view]').forEach(el=>{
    if(el.querySelector('.nav-icon'))return;
    const node=document.createElement('span');node.className='nav-icon';node.innerHTML=uiIcon(el.dataset.view==="intake"?"send":el.dataset.view);
    el.insertBefore(node,el.firstChild);
  });
  for(const [selector,icon] of [['.filters-menu>summary','sliders'],['.column-menu>summary','layers']]){
    for(const summary of document.querySelectorAll(selector)){
      if(!summary.querySelector('.ui-icon'))summary.insertAdjacentHTML('afterbegin',uiIcon(icon));
    }
  }
  const named={'sidebar-toggle':'panel-left','run-button':'play','refresh-button':'refresh','save-settings':'check','save-profile':'check','download-selected-telegram':'download','open-data':'external'};
  for(const [id,name] of Object.entries(named)){
    const el=$(id);if(el&&!el.querySelector('.ui-icon'))el.insertAdjacentHTML('afterbegin',uiIcon(name));
  }
  document.querySelectorAll('.toolbar-search').forEach(el=>el.classList.add('search-input'));

}

return {uiIcon, installUiIcons};
}
root.ViralUiIcons=Object.freeze({create});
})(globalThis);
