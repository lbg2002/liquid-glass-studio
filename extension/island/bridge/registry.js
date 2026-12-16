// Built-in descriptors only. No filesystem/remote module paths.
const registry = [
    {id:'page.chrome',kind:'external',factoryKey:'pagePreview',desktopIds:['google-chrome.desktop'],requires:['island-api','webextension','native-host'],scopes:['pages.preview'],defaultEnabled:false},
    {id:'browser.chrome',kind:'external',factoryKey:'browserDownloads',desktopIds:['google-chrome.desktop'],requires:['island-api','webextension','native-host'],scopes:['downloads.read'],defaultEnabled:false},
    {id:'browser.edge',kind:'external',factoryKey:'browserDownloads',desktopIds:['microsoft-edge.desktop','microsoft-edge-stable.desktop'],requires:['island-api','webextension','native-host'],scopes:['downloads.read'],defaultEnabled:false},
    {id:'browser.firefox',kind:'external',factoryKey:'browserDownloads',desktopIds:['firefox.desktop','firefox_firefox.desktop','org.mozilla.firefox.desktop'],requires:['island-api','webextension','native-host'],scopes:['downloads.read'],defaultEnabled:false},
    {id:'browser.chromium',kind:'external',factoryKey:'browserDownloads',desktopIds:['chromium.desktop','chromium-browser.desktop','chromium_chromium.desktop'],requires:['island-api','webextension','native-host'],scopes:['downloads.read'],defaultEnabled:false},
];
for(const descriptor of registry){
    for(const v of Object.values(descriptor))if(Array.isArray(v))Object.freeze(v);
    Object.freeze(descriptor);
}
export const DESCRIPTORS=Object.freeze(registry);
export function descriptorFor(id){return DESCRIPTORS.find(d=>d.id===id)||null;}
