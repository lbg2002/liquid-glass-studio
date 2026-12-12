const plain = (v,max) => typeof v==='string'&&v.trim().length>0&&v.length<=max&&!/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/.test(v);
const buttonId = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,47}$/;
const keys=(obj,allowed)=>obj&&typeof obj==='object'&&!Array.isArray(obj)&&Object.keys(obj).every(k=>allowed.includes(k));
export function validateComponents(input){
    if(!Array.isArray(input)||input.length<1||input.length>8)throw Error('Expected 1–8 components');
    let rows=0,buttons=0;const ids=new Set();
    const out=input.map(item=>{
        if(!item||typeof item!=='object'||Array.isArray(item))throw Error('Invalid component');
        const t=item.type;
        if(t==='text'&&keys(item,['type','value'])&&plain(item.value,120)){rows+=2;return {...item};}
        if(t==='metric'&&keys(item,['type','label','value'])&&plain(item.label,40)&&plain(item.value,40)){rows++;return {...item};}
        if(t==='list'&&keys(item,['type','items'])&&Array.isArray(item.items)&&item.items.length>=1&&item.items.length<=3&&item.items.every(x=>plain(x,72))){rows+=item.items.length;return {...item,items:[...item.items]};}
        if(t==='checklist'&&keys(item,['type','items'])&&Array.isArray(item.items)&&item.items.length>=1&&item.items.length<=3&&item.items.every(x=>keys(x,['label','done'])&&plain(x.label,72)&&typeof x.done==='boolean')){rows+=item.items.length;return {...item,items:item.items.map(x=>({...x}))};}
        if(t==='progress'&&keys(item,['type','label','value'])&&(item.label===undefined||plain(item.label,40))&&Number.isFinite(item.value)&&item.value>=0&&item.value<=1){rows+=2;return {...item};}
        if(t==='button'&&keys(item,['type','id','label'])&&typeof item.id==='string'&&buttonId.test(item.id)&&plain(item.label,32)&&!ids.has(item.id)){ids.add(item.id);buttons++;return {...item};}
        throw Error('Invalid or unsupported '+String(t)+' component');
    });
    if(rows>8||buttons>3)throw Error('Card exceeds 8 content rows or 3 buttons');
    return out;
}
export function validateInteraction(item){
    if(!keys(item,['type','options','placeholder']))throw Error('Invalid interaction');
    const type=item.type;
    if(type==='input'){
        if(item.options!==undefined|| (item.placeholder!==undefined&&!plain(item.placeholder,80)))throw Error('Invalid input prompt');
        return {type,placeholder:item.placeholder||'输入回复内容…'};
    }
    if(type==='confirm'||type==='approve'){
        if(item.options!==undefined||item.placeholder!==undefined)throw Error('Confirmation options are fixed');
        return {type};
    }
    if(['choice','multi','form'].includes(type)&&item.placeholder===undefined&&Array.isArray(item.options)&&item.options.length>=2&&item.options.length<=3){
        const ids=new Set();
        const options=item.options.map(o=>{
            if(!keys(o,['id','label'])||typeof o.id!=='string'||!buttonId.test(o.id)||!plain(o.label,32)||ids.has(o.id))throw Error('Invalid choice');
            ids.add(o.id);return {id:o.id,label:o.label};
        });
        return {type,options};
    }
    throw Error('Unsupported interaction or choice count (2–3)');
}
export function actionSpec(p){
    const type=p.interaction?.type;
    if(type==='confirm')return [{id:'confirm',label:'确认'},{id:'cancel',label:'取消'}];
    if(type==='approve')return [{id:'approve',label:'同意请求'},{id:'deny',label:'拒绝'}];
    if(['choice','multi','form'].includes(type))return p.interaction.options;
    return (p.components||[]).filter(x=>x.type==='button').map(({id,label})=>({id,label}));
}
export function isInteractive(p){return Boolean(p.interaction||actionSpec(p).length);}
export function interactionEvent(p,type,value){
    if (p.interaction?.type === 'multi') {
        const options = p.interaction.options;
        if (type !== 'action' || !Array.isArray(value) || !value.length ||
            value.length > options.length || new Set(value).size !== value.length ||
            value.some(id => !options.some(o => o.id === id))) return null;
        return {status:'answered', type:'multi', selections:[...value]};
    }
    if (p.interaction?.type === 'form') {
        const options = p.interaction.options;
        if (type !== 'action' || !keys(value,options.map(o=>o.id)) ||
            !options.every(o => Object.hasOwn(value,o.id) && plain(value[o.id],120))) return null;
        return {status:'answered',type:'form',fields:Object.fromEntries(
            options.map(o=>[o.id,value[o.id].trim()]))};
    }
    if(type==='reply'){
        if(p.interaction?.type!=='input'||!plain(value,500))return null;
        return {status:'answered',type:'reply',text:value.trim()};
    }
    if(type==='action'&&actionSpec(p).some(x=>x.id===value)){
        if((p.interaction?.type==='confirm'&&value==='cancel')||(p.interaction?.type==='approve'&&value==='deny'))
            return {status:'denied',type:'action',action:value};
        return {status:'answered',type:'action',action:value};
    }
    return null;
}
