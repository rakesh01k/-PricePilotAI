import React from 'react';
import { createRoot } from 'react-dom/client';
import { Search, Upload, Sparkles, Clock3, ShieldCheck, ExternalLink, RefreshCw, ArrowRight, BarChart3, Database, CheckCircle2, Menu } from 'lucide-react';
import { createClient } from '@supabase/supabase-js';
import './style.css';

const API = (import.meta.env.VITE_API_URL || 'https://pricepilot-ai-api.onrender.com').replace(/\/$/, '');
const SUPABASE_URL = import.meta.env.VITE_SUPABASE_URL || '';
const SUPABASE_ANON_KEY = import.meta.env.VITE_SUPABASE_ANON_KEY || '';
const supabase = SUPABASE_URL && SUPABASE_ANON_KEY
  ? createClient(SUPABASE_URL, SUPABASE_ANON_KEY)
  : null;
type Product = {id?:number;name:string;retailer:string;price:number;currency:string;image?:string;url?:string;category?:string;brand?:string;model_number?:string;availability?:string;delivery_days?:number;warranty?:string;source_type:string;rating?:number;review_count?:number;product_id?:string|number;description?:string};
type WebResult = {title:string;url:string;site:string;snippet:string;image?:string};
type ModelOption = {model:string;configured:boolean};
type ShoppingSource = {provider:string;configured:boolean};
const SHOPPING_SOURCE_LABELS:Record<string,string>={serper_shopping:'Serper Shopping',serpapi_amazon:'Amazon (SerpApi)',serpapi_flipkart:'Flipkart (SerpApi)',ebay_browse:'eBay Browse',serpapi_google_web:'Google Web (SerpApi)',gemini_web_search:'Gemini Web Search',openai_web_search:'OpenAI Web Search'};
function isGoogleRedirectHost(host:string):boolean{
  return /(^|\.)google\.[a-z.]+$/i.test(host)||/(^|\.)googleadservices\.com$/i.test(host);
}
function imageSource(value:unknown):string|undefined{
  const candidate=typeof value==='string'?value:
    Array.isArray(value)?value.find(item=>typeof item==='string'):
    value&&typeof value==='object'?((value as any).url||(value as any).src||(value as any).thumbnail):undefined;
  if(typeof candidate!=='string'||!candidate.trim())return undefined;
  const trimmed=candidate.trim();
  const normalized=trimmed.startsWith('//')?`https:${trimmed}`:trimmed;
  try{const parsed=new URL(normalized);return parsed.protocol==='https:'||parsed.protocol==='http:'?parsed.href:undefined;}catch{return undefined;}
}
function retailerDestination(product:Product):{url:string;label:string}|undefined{
  if(!product.url)return undefined;
  let host='';
  let parsed:URL;
  try{parsed=new URL(product.url);host=parsed.hostname.toLowerCase();}catch{return undefined;}
  if(!['http:','https:'].includes(parsed.protocol))return undefined;
  if(!isGoogleRedirectHost(host)){
    return {url:parsed.href,label:product.source_type==='web_result'?'Visit website':'Visit retailer'};
  }
  // Shopping/ad links sometimes wrap the retailer destination in a URL query
  // parameter. Prefer that real destination so the card opens the store itself.
  for(const key of ['adurl','url','redirect_url','q']){
    const candidate=parsed.searchParams.get(key);
    if(!candidate)continue;
    try{
      const destination=new URL(candidate);
      if(['http:','https:'].includes(destination.protocol)&&!isGoogleRedirectHost(destination.hostname)){
        return {url:destination.href,label:product.source_type==='web_result'?'Visit website':'Visit retailer'};
      }
    }catch{/* Not an embedded URL; continue with retailer-specific fallbacks. */}
  }
  const query=encodeURIComponent(product.name);
  const retailer=product.retailer.toLowerCase();
  if(retailer.includes('fonezone'))return {url:`https://fonezone.com/search?q=${query}`,label:'Search retailer'};
  if(retailer.includes('flipkart')||retailer.includes('shopsy'))return {url:`https://www.flipkart.com/search?q=${query}`,label:'Search retailer'};
  if(retailer.includes('amazon'))return {url:`https://www.amazon.in/s?k=${query}`,label:'Search retailer'};
  if(retailer.includes('myntra'))return {url:`https://www.myntra.com/search?q=${query}`,label:'Search retailer'};
  if(retailer.includes('croma'))return {url:`https://www.croma.com/searchB?q=${query}`,label:'Search retailer'};
  if(retailer.includes('reliance digital'))return {url:`https://www.reliancedigital.in/search?q=${query}`,label:'Search retailer'};
  if(retailer.includes('meesho'))return {url:`https://www.meesho.com/search?q=${query}`,label:'Search retailer'};
  if(retailer.includes('nykaa'))return {url:`https://www.nykaa.com/search/result/?q=${query}`,label:'Search retailer'};
  if(retailer.includes('ajio'))return {url:`https://www.ajio.com/search/?text=${query}`,label:'Search retailer'};
  if(retailer.includes('snapdeal'))return {url:`https://www.snapdeal.com/search?keyword=${query}`,label:'Search retailer'};
  if(retailer.includes('tatacliq')||retailer.includes('tata cliq'))return {url:`https://www.tatacliq.com/search/?searchCategory=all&text=${query}`,label:'Search retailer'};
  return undefined;
}
function dealUrl(product:Product):string|undefined{
  return retailerDestination(product)?.url;
}
function googleShoppingUrl(product:Product):string|undefined{
  if(!product.name.trim())return undefined;
  if(product.url){
    try{
      const source=new URL(product.url);
      if(['http:','https:'].includes(source.protocol)&&/(^|\.)google\.[a-z.]+$/i.test(source.hostname))return source.href;
    }catch{/* Use a Google Shopping search when the source URL is not usable. */}
  }
  const search=new URL('https://www.google.com/search');
  search.searchParams.set('tbm','shop');
  search.searchParams.set('q',product.name);
  return search.href;
}
async function apiFetch(input:RequestInfo|URL, init:RequestInit={}):Promise<Response>{
  const headers=new Headers(init.headers);
  if(supabase){
    const {data,error}=await supabase.auth.getSession();
    if(error)throw error;
    if(data.session?.access_token)headers.set('Authorization',`Bearer ${data.session.access_token}`);
  }
  return fetch(input,{...init,headers});
}
function App() {
  const [showLanding,setShowLanding]=React.useState(true);
  const [query,setQuery]=React.useState(''); const [budget,setBudget]=React.useState('');
  const [products,setProducts]=React.useState<Product[]>([]); const [rankings,setRankings]=React.useState<any[]>([]); const [similar,setSimilar]=React.useState<any[]>([]);
  const [sourceStatus,setSourceStatus]=React.useState<any[]>([]);   const [sortOrder,setSortOrder]=React.useState<'relevance'|'price-low'|'price-high'>('price-low');
  const [message,setMessage]=React.useState('Search any product or category for live retailer offers, compare saved offers, or import a sourced CSV feed.');
  const [loading,setLoading]=React.useState(false); const [selected,setSelected]=React.useState<Product|null>(null);
  const [history,setHistory]=React.useState<any[]>([]); const [reviews,setReviews]=React.useState<any>(null);
  const [groupView,setGroupView]=React.useState<Product[]|null>(null);
  const [apiState,setApiState]=React.useState<'checking'|'connected'|'offline'>('checking');
  const [modelOptions,setModelOptions]=React.useState<ModelOption[]>([]);
  const [shoppingSources,setShoppingSources]=React.useState<ShoppingSource[]>([]);
  const [selectedShoppingSources,setSelectedShoppingSources]=React.useState<string[]>([]);
  const [selectedModel,setSelectedModel]=React.useState('auto');
  const [aiComparison,setAiComparison]=React.useState<any>(null);
  const [conflicts,setConflicts]=React.useState<any[]>([]);
  const [authUser,setAuthUser]=React.useState<{email?:string}|null>(null);
  const [authReady,setAuthReady]=React.useState(false);
  const [authMode,setAuthMode]=React.useState<'sign_in'|'sign_up'>('sign_in');
  const [authEmail,setAuthEmail]=React.useState('');
  const [authPassword,setAuthPassword]=React.useState('');
  const [authBusy,setAuthBusy]=React.useState(false);
  const [authMessage,setAuthMessage]=React.useState('');
  const quickSearches=['wireless headphones','air fryer','laptop','running shoes'];
  React.useEffect(()=>{
    if(!supabase){setAuthReady(true);return;}
    let active=true;
    const {data:{subscription}}=supabase.auth.onAuthStateChange((_event,session)=>{
      if(active){setAuthUser(session?.user??null);setAuthReady(true);}
    });
    void supabase.auth.getSession().then(({data,error})=>{
      if(!active)return;
      if(error)setAuthMessage(error.message);
      setAuthUser(data.session?.user??null);
      setAuthReady(true);
    });
    return ()=>{active=false;subscription.unsubscribe();};
  },[]);
  React.useEffect(()=>{Promise.all([fetch(API+'/api/health'),fetch(API+'/api/providers')]).then(async([health,providerResponse])=>{if(!health.ok||!providerResponse.ok)throw Error('API unavailable');const data=await providerResponse.json();setModelOptions(data.pricescout_models||[]);const sources=data.shopping_search?.sources||[];setShoppingSources(sources);setSelectedShoppingSources(sources.map((source:ShoppingSource)=>source.provider));setApiState('connected');}).catch(()=>setApiState('offline'));},[]);
  async function submitAuth(event:React.FormEvent){
    event.preventDefault();
    if(!supabase){setAuthMessage('Sign-in is not configured. Set the Supabase URL and public anon key in the frontend deployment settings.');return;}
    setAuthBusy(true);setAuthMessage('');
    try{
      if(authMode==='sign_up'){
        const {data,error}=await supabase.auth.signUp({email:authEmail,password:authPassword});
        if(error)throw error;
        if(!data.session)setAuthMessage('Account created. Check your email to confirm it, then sign in.');
      }else{
        const {error}=await supabase.auth.signInWithPassword({email:authEmail,password:authPassword});
        if(error)throw error;
      }
    }catch(error){
      setAuthMessage(error instanceof Error?error.message:'Authentication failed.');
    }finally{setAuthBusy(false);}
  }
  async function signOut(){
    if(!supabase)return;
    const {error}=await supabase.auth.signOut();
    if(error)setMessage(`Sign out failed: ${error.message}`);
  }
  function toggleShoppingSource(provider:string){
    if(!shoppingSources.some(source=>source.provider===provider&&source.configured))return;
    const next=selectedShoppingSources.includes(provider)
      ?selectedShoppingSources.filter(source=>source!==provider)
      :[...selectedShoppingSources,provider];
    setSelectedShoppingSources(next);
    setAiComparison(null);
    setMessage(next.length===0
      ?'No live search sources selected. Searches will show saved offers only.'
      :'Shopping APIs updated. Select Compare offers to run a new search and AI comparison.');
  }
  async function responseJson(response:Response){const data=await response.json().catch(()=>({detail:'The API returned an unreadable response.'}));if(!response.ok){const detail=data.detail;const reason=typeof detail==='string'?detail:Array.isArray(detail)?detail.map((item:any)=>item.msg).filter(Boolean).join('; '):`Request failed (${response.status})`;throw Error(reason||`Request failed (${response.status})`);}return data;}
  async function search(term=query){
    const raw=term.trim();
    if(raw.length<2){setMessage('Enter at least two characters.');return;}
    const isUrl=/^https?:\/\//i.test(raw);
    const normalized=raw.replace(/\s+/g,' ').trim();
    let clean=normalized;
    let searchNote='';
    if(!isUrl&&normalized.length>100){
      const title=normalized.split(/\s+(?:[-–—|•])\s+/)[0].trim();
      clean=(title.length>=12?title:normalized).slice(0,100).trim();
      searchNote=` Comparing using “${clean}”.`;
    }
    setLoading(true);setAiComparison(null);setSelected(null);setGroupView(null);setProducts([]);setSimilar([]);setRankings([]);setConflicts([]);setSourceStatus([]);
    try{
      const livePromise=selectedShoppingSources.length===0
        ?Promise.resolve({configured:false,offers:[],web_results:[],sources:[],similar:[],message:'No live search sources selected.'})
        :isUrl
          ?apiFetch(`${API}/api/discovery/from-url`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({url:clean,sources:selectedShoppingSources})}).then(responseJson)
          :(()=>{const params=new URLSearchParams({query:clean,limit:'100'});selectedShoppingSources.forEach(source=>params.append('sources',source));return apiFetch(`${API}/api/discovery/search?${params}`).then(responseJson);})();
      const [savedResult,live]=await Promise.all([
        isUrl?Promise.resolve({products:[]}):apiFetch(`${API}/api/compare?query=${encodeURIComponent(clean)}`).then(responseJson),
        livePromise
      ]);
      const saved=savedResult.products||[], liveOffers=live.configured?(live.offers||[]):[], webListings=(live.web_results||[]).map((item:WebResult)=>({name:item.title,retailer:item.site,price:0,currency:'INR',url:item.url,image:item.image,description:item.snippet,source_type:'web_result'} as Product)), offers=[...saved,...liveOffers,...webListings];
      setProducts(offers);setSourceStatus(live.sources||[]);setSimilar(live.similar||[]);
      if(!isUrl&&selectedShoppingSources.length>0){
        try{
          const request:any={query:clean,selection_mode:selectedModel==='auto'?'auto':'manual',shopping_sources:selectedShoppingSources,
            search_offers:liveOffers.map((item:any)=>({name:item.name,retailer:item.retailer,price:item.price,currency:item.currency||'INR',url:item.url,image:item.image})),
            web_research:live.web_results||[]};
          if(selectedModel!=='auto')request.manual_model=selectedModel;
          if(budget)request.question=`Prefer offers at or below INR ${budget}.`;
          const comparison=await responseJson(await apiFetch(`${API}/api/v1/compare`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(request)}));
          const offer=(comparison.offers||[]).find((item:any)=>item.offer_id===comparison.recommended_offer_id);
          setAiComparison({status:comparison.status,model:comparison.chosen_model||(selectedModel==='auto'?'Automatic':selectedModel),recommendation:comparison.rationale,offer,details:comparison.product_details||[],researchSources:comparison.research_sources||[],error:comparison.message||comparison.clarification_question});
        }catch(error:any){setAiComparison({error:error.message||'AI offer comparison failed.'});}
      }
      const sourceNotice=(live.sources||[]).map((source:any)=>source.message).find((value:string)=>value&&value.includes('Google corrected the spelling'));
      const failedSources=(live.sources||[]).filter((source:any)=>source.error||(!source.configured&&source.message)).map((source:any)=>SHOPPING_SOURCE_LABELS[source.provider]||source.provider);
      const failureNote=failedSources.length?` Failed/unavailable sources: ${failedSources.join(', ')}. Showing working sources only.`:'';
      const noLiveSource=!live.configured&&!isUrl;
      setMessage((selectedShoppingSources.length===0
        ?`${saved.length} saved offer(s). No live search sources selected; showing saved offers only.`
        :saved.length+liveOffers.length
        ?`${saved.length} saved offer(s) and ${liveOffers.length} live offer(s). ${webListings.length?`${webListings.length} website listing(s) are included without a verified price. `:''}${sourceNotice||'Prices and stock can change; verify with the retailer.'}`
        :webListings.length?`No priced retailer offers matched. ${webListings.length} website listing(s) are included below without a verified price.`
        :noLiveSource
          ?'No offers are available yet. Add a shopping API key or GOOGLE_API_KEY / GEMINI_API_KEY to backend/.env to enable live product research.'
          :live.message||'No matching offers were returned. Try a more specific product name or import a sourced retailer CSV.')+failureNote+searchNote);
      if(!isUrl){
        const [advisorResult,conflictResult]=await Promise.allSettled([
          apiFetch(`${API}/api/advisor?query=${encodeURIComponent(clean)}${budget?`&budget=${encodeURIComponent(budget)}`:''}`).then(responseJson),
          apiFetch(`${API}/api/products/contradictions`).then(responseJson)
        ]);
        if(advisorResult.status==='fulfilled')setRankings(advisorResult.value.ranked||[]);
        if(conflictResult.status==='fulfilled')setConflicts(conflictResult.value.conflicts||[]);
      }
    }catch(e:any){setMessage(e.message||'Could not connect to the API. Check that the backend is running and try again.');}
    finally{setLoading(false);}
  }
  async function details(p:Product){if(!p.id)return;setSelected(p);try{const [h,r]=await Promise.all([apiFetch(`${API}/api/products/${p.id}/history`).then(responseJson),apiFetch(`${API}/api/reviews/${p.id}`).then(responseJson)]);setHistory(h.snapshots||[]);setReviews(r);}catch(e:any){setMessage(e.message||'Could not load offer details.');}}
  async function upload(file?:File){if(!file)return;const fd=new FormData();fd.append('file',file);setLoading(true);try{const d=await responseJson(await apiFetch(API+'/api/products/import-csv',{method:'POST',body:fd}));setMessage(`${d.created} sourced row(s) imported.${d.rejected?.length?` ${d.rejected.length} row(s) skipped (missing/invalid fields — no values assumed).`:''}${d.skipped_duplicates?.length?` ${d.skipped_duplicates.length} duplicate row(s) skipped.`:''}${d.clarification?` ${d.clarification}`:''} Search to compare them.`);}catch(e:any){setMessage(e.message||'CSV import failed.');}finally{setLoading(false);}}
  async function refreshHistory(){if(!selected)return;try{await responseJson(await apiFetch(`${API}/api/products/${selected.id}/snapshot`,{method:'POST'}));await details(selected);}catch(e:any){setMessage(e.message||'Could not record price history.');}}
  const format=(p:Product)=>new Intl.NumberFormat('en-IN',{style:'currency',currency:p.currency||'INR',maximumFractionDigits:0}).format(p.price);
  const score=(id:number)=>rankings.find(r=>r.product_id===id);   const displayedProducts=[...products].sort((a,b)=>{if(sortOrder==='relevance')return Number(a.source_type==='web_result')-Number(b.source_type==='web_result');const ca=(a.currency||'INR').toUpperCase(),cb=(b.currency||'INR').toUpperCase();if(ca!==cb)return ca<cb?-1:1;return sortOrder==='price-low'?(a.price||Infinity)-(b.price||Infinity):(b.price||-Infinity)-(a.price||-Infinity);});
  const groupKey=(p:Product)=>p.source_type==='web_result'?'web:'+p.url:p.product_id!=null?'id:'+p.product_id:p.name.toLowerCase().replace(/[^a-z0-9]+/g,' ').trim();
  const groups=new Map<string,Product[]>(); for(const p of products){const k=groupKey(p); if(!groups.has(k))groups.set(k,[]); groups.get(k)!.push(p);}
  const lowest=new Set<string>(); let bestGroup:{best:Product;count:number}|null=null;
  for(const list of groups.values()){const sorted=[...list].sort((a,b)=>a.price-b.price); if(list.length>1)lowest.add(sorted[0].url??sorted[0].name+sorted[0].retailer); if(!bestGroup||list.length>bestGroup.count)bestGroup={best:sorted[0],count:list.length};}
  function enterApp(term?:string){
    if(term)setQuery(term);
    setShowLanding(false);
    window.scrollTo({top:0,behavior:'smooth'});
  }
  if(showLanding){
    return <main className="landing-page">
      <nav className="landing-nav" aria-label="Primary navigation">
        <a className="landing-brand" href="#" onClick={e=>{e.preventDefault();setShowLanding(true);}}>
          <span className="landing-mark">P</span>
          <span>PricePilot <b>AI</b></span>
        </a>
        <div className="landing-links">
          <a href="#features">Features</a>
          <a href="#how-it-works">How it works</a>
          <button className="nav-login" onClick={()=>enterApp()}>Open app</button>
        </div>
        <button className="landing-menu" aria-label="Open app" onClick={()=>enterApp()}><Menu size={20}/></button>
      </nav>

      <section className="landing-hero">
        <div className="landing-copy">
          <div className="landing-eyebrow"><span><Sparkles size={13}/></span> AI-powered price intelligence</div>
          <h1>Shop smarter.<br/><em>Pay less.</em></h1>
          <p>Compare live retailer offers, sourced feeds, and AI insights in one place. Make your next purchase with confidence, not guesswork.</p>
          <div className="landing-actions">
            <button className="primary-cta" onClick={()=>enterApp()}>Start comparing <ArrowRight size={17}/></button>
            <a className="secondary-cta" href="#how-it-works">See how it works</a>
          </div>
          <div className="landing-trust">
            <span><CheckCircle2 size={15}/> Verified sources</span>
            <span><CheckCircle2 size={15}/> AI recommendations</span>
            <span><CheckCircle2 size={15}/> Private accounts</span>
          </div>
        </div>

        <div className="landing-visual" aria-label="Price comparison preview">
          <div className="visual-glow"/>
          <div className="comparison-window">
            <div className="window-top">
              <div className="window-dots"><i/><i/><i/></div>
              <div className="window-search"><Search size={14}/> wireless headphones</div>
            </div>
            <div className="window-content">
              <div className="window-heading"><div><small>Best match</small><strong>Price comparison</strong></div><span>4 offers</span></div>
              <div className="product-preview">
                <div className="preview-image"><div className="headphones"><i/><i/><b/></div></div>
                <div className="preview-details">
                  <small>Premium wireless</small>
                  <h3>Studio ANC Headphones</h3>
                  <div className="preview-meta"><span>★ 4.8</span><span>Free delivery</span></div>
                </div>
                <div className="preview-price"><small>Best price</small><strong>₹7,499</strong><span>Save ₹1,200</span></div>
              </div>
              <div className="seller-preview"><span><i className="seller-a">A</i><b>Amazon</b></span><strong>₹7,499 <em>Best</em></strong></div>
              <div className="seller-preview"><span><i className="seller-f">F</i><b>Flipkart</b></span><strong>₹7,899</strong></div>
              <div className="seller-preview"><span><i className="seller-c">C</i><b>Croma</b></span><strong>₹8,299</strong></div>
            </div>
          </div>
        </div>
      </section>

      <section className="landing-proof" id="features">
        <div><strong>Live</strong><span>Retailer coverage</span></div>
        <i/>
        <div><strong>AI</strong><span>Smart recommendations</span></div>
        <i/>
        <div><strong>1 view</strong><span>All offers compared</span></div>
      </section>

      <section className="landing-features" id="how-it-works">
        <div className="feature-heading"><div className="landing-eyebrow">Built for better decisions</div><h2>Everything you need to buy confidently</h2></div>
        <div className="feature-grid">
          <article><span className="feature-icon"><Search size={20}/></span><h3>Search across sources</h3><p>Find products from connected retailers, web listings, and your own sourced feeds.</p></article>
          <article><span className="feature-icon"><BarChart3 size={20}/></span><h3>Compare with clarity</h3><p>See prices, delivery, ratings, warranties, and seller details in a consistent view.</p></article>
          <article><span className="feature-icon"><Database size={20}/></span><h3>Keep the evidence</h3><p>Track stored prices and transparent AI reasoning instead of relying on guesswork.</p></article>
        </div>
      </section>
    </main>;
  }
  if(!authReady)return <main className="app"><header><a className="brand" href="#"><span className="mark">P</span><span>PricePilot<em>AI</em></span></a></header><section className="auth-panel"><p>Checking your secure session…</p></section></main>;
  if(!authUser)return <main className="app">
    <header><a className="brand" href="#"><span className="mark">P</span><span>PricePilot<em>AI</em></span></a><span className="secure"><ShieldCheck size={15}/> Private product workspace</span></header>
    <section className="auth-panel"><div className="eyebrow">PRIVATE PRODUCT WORKSPACE</div><h1>{authMode==='sign_up'?'Create your account':'Sign in to PricePilot'}</h1>
      <p>Your saved products and price history are private to your account.</p>
      <form className="auth-form" onSubmit={submitAuth}>
        <label>Email<input type="email" autoComplete="email" required value={authEmail} onChange={event=>setAuthEmail(event.target.value)} /></label>
        <label>Password<input type="password" autoComplete={authMode==='sign_up'?'new-password':'current-password'} minLength={8} required value={authPassword} onChange={event=>setAuthPassword(event.target.value)} /></label>
        <button type="submit" disabled={authBusy||!supabase}>{authBusy?'Please wait…':authMode==='sign_up'?'Create account':'Sign in'}</button>
      </form>
      {authMessage&&<p className="auth-message" role="status">{authMessage}</p>}
      {!supabase&&<p className="auth-message" role="alert">Sign-in is not configured for this deployment. Set the Supabase project URL and public anon key.</p>}
      <button className="auth-switch" onClick={()=>{setAuthMode(authMode==='sign_in'?'sign_up':'sign_in');setAuthMessage('');}}>{authMode==='sign_up'?'Already have an account? Sign in':'New here? Create an account'}</button>
    </section>
  </main>;
  return <main className="app">
    <header><a className="brand" href="#"><span className="mark">P</span><span>PricePilot<em>AI</em></span></a><div className="header-right"><span className={`live ${apiState}`}><i/>{apiState==='connected'?'API connected':apiState==='offline'?'API unavailable':'Checking API…'}</span><span className="secure"><ShieldCheck size={15}/> Evidence-led shopping · {authUser.email}</span><button className="sign-out" onClick={()=>void signOut()}>Sign out</button></div></header>
    <section className="hero">
      <div className="eyebrow">PRICE INTELLIGENCE · CA4 PROJECT</div>
      <h1>A clearer way to<br/><span>choose what to buy.</span></h1>
      <p>Search products across categories, compare sourced retailer offers, and keep the evidence behind every recommendation.</p>
      <div className="searchbox"><Search size={19}/><input aria-label="Search products or paste a product URL" value={query} onChange={e=>setQuery(e.target.value)} onKeyDown={e=>e.key==='Enter'&&search()} placeholder="Search a product, or paste a product URL (amazon/flipkart/…)"/><input aria-label="Maximum budget in rupees" className="budget" value={budget} onChange={e=>setBudget(e.target.value)} type="number" min="1" placeholder="Budget ₹"/><button onClick={()=>{void search();}} disabled={loading}>{loading?'Working…':'Compare offers'}</button></div>
      <div className="model-select-row">
        <label htmlFor="model-picker">AI recommendation model</label>
        <select id="model-picker" value={selectedModel} onChange={e=>{const value=e.target.value;if(value.startsWith('shopping:')){toggleShoppingSource(value.slice('shopping:'.length));return;}setSelectedModel(value);}}>
          <option value="auto">Auto (recommended)</option>
          {modelOptions.map(model=>{
            const name=model.model.startsWith('gemini-')?`Google Gemini — ${model.model}`:model.model.startsWith('openai/')?`Groq — ${model.model.split('/')[1]}`:model.model.startsWith('qwen/')?`OpenRouter — ${model.model.split('/')[1]}`:model.model;
            return <option key={model.model} value={model.model} disabled={!model.configured}>{name}{model.configured?'':' (not configured)'}</option>;
          })}
          <option disabled>── Live Search Sources ──</option>
          {shoppingSources.map(source=><option key={source.provider} value={`shopping:${source.provider}`} disabled={!source.configured}>{SHOPPING_SOURCE_LABELS[source.provider]||source.provider.replaceAll('_',' ')}{source.configured?(selectedShoppingSources.includes(source.provider)?' · selected':' · click to select'):' (not configured)'}</option>)}
        </select>
      </div>
      <div className="quick-searches"><span>Popular searches</span>{quickSearches.map(term=><button key={term} onClick={()=>{void search(term);}}>{term}</button>)}</div>
    </section>
    <div className="toolbar"><div className="tabs"><span>Compare offers</span></div><label className="import"><Upload size={15}/> Import retailer CSV<input type="file" accept=".csv,text/csv" onChange={e=>upload(e.target.files?.[0])}/></label></div>
    <section className="content"><div className="section-title"><div><div className="eyebrow">YOUR RESULTS</div><h2>Offer comparison</h2></div><div className="results-tools"><label className="sort-control">Sort<select value={sortOrder} onChange={e=>setSortOrder(e.target.value as any)}><option value="relevance">Recommended</option><option value="price-low">Price: low to high</option><option value="price-high">Price: high to low</option></select></label><span className="result-count">{products.length} listings</span></div></div>
      <p className="message">{message}</p>
      {products.length===0&&<div className="empty-state"><div className="empty-icon"><Search size={21}/></div><h3>{loading?'Finding retailer offers…':apiState==='offline'?'Connect the PricePilot API':'Start with a product search'}</h3><p>{loading?'Checking connected shopping sources and your saved offers.':apiState==='offline'?'Start the backend API to search imported offers and connected shopping sources.':'Try a specific product name or model, or import a retailer CSV to compare your own sourced offers.'}</p><div className="empty-actions">{quickSearches.slice(0,3).map(term=><button key={term} onClick={()=>void search(term)}>{term}</button>)}</div></div>}
      {bestGroup&&bestGroup.count>1&&<p className="message compare-summary">Lowest price: <strong>{format(bestGroup.best)}</strong> at <strong>{bestGroup.best.retailer}</strong> — compared across {bestGroup.count} listings for “{bestGroup.best.name}”. {dealUrl(bestGroup.best)&&<a href={dealUrl(bestGroup.best)} target="_blank" rel="noreferrer">Open best deal <ExternalLink size={12}/></a>}</p>}
      {conflicts.length>0&&<p className="message">Data conflicts detected in {conflicts.length} stored offer group(s): {conflicts.map((c:any)=>c.conflicts.map((x:any)=>x.field).join('/')).join(', ')}. Conflicting values are reported, not silently resolved.</p>}
      {sourceStatus.length>0&&<p className="source-status">{sourceStatus.map((source:any)=><span key={source.provider}>{SHOPPING_SOURCE_LABELS[source.provider]||source.provider.replaceAll('serpapi_','').replaceAll('_shopping',' shopping').replaceAll('_',' ')}: {source.error||(!source.count&&source.message)?(source.error||source.message):source.configured?`${source.count||0}${source.provider==='serpapi_google_web'||source.provider==='gemini_web_search'||source.provider==='openai_web_search'?' web pages':' offers'}${source.rejected_irrelevant_count?` · ${source.rejected_irrelevant_count} filtered`:''}`:'not configured'}</span>)}</p>}
      {products.length>0&&<div className="offer-grid">{displayedProducts.map(p=>{
        const retailerLink=retailerDestination(p);
        const shoppingLink=p.source_type.startsWith('live_')?googleShoppingUrl(p):undefined;
        return <article className={`offer-card ${selected?.url===p.url?'chosen':''}`} key={p.id??p.url??`${p.source_type}:${p.retailer}:${p.product_id??p.name}`} onClick={()=>{if(p.source_type==='web_result'){const target=dealUrl(p);if(target)window.open(target,'_blank','noopener,noreferrer');return;}setGroupView(groups.get(groupKey(p))??[p]);if(p.id)details(p);}}>
          <div className="offer-card-image"><div className="image-placeholder">{p.category||'PRODUCT'}</div>{imageSource(p.image)&&<img src={imageSource(p.image)} alt={p.name} loading="lazy" decoding="async" referrerPolicy="no-referrer" onError={e=>e.currentTarget.remove()}/>}<span className="listing-badge">{p.source_type==='live_amazon'?'AMAZON':p.source_type==='live_flipkart'?'FLIPKART':p.source_type==='live_ebay'?'EBAY':p.source_type==='live_google_shopping'?p.retailer.toUpperCase():p.source_type==='web_result'?'WEB LISTING':p.source_type.replaceAll('_',' ').toUpperCase()}</span></div>
          <div className="offer-card-content"><div className="offer-card-top"><span className="product-tag">{p.category||'PRODUCT'}</span>{p.rating&&<span className="card-rating">★ {p.rating}{p.review_count?` · ${p.review_count}`:''}</span>}</div><h3>{p.name}</h3><div className="card-retailer">{p.retailer}</div>{p.description&&<p className="web-listing-description">{p.description}</p>}<div className="card-facts">{p.brand&&<span>{p.brand}</span>}{p.availability&&<span>{p.availability}</span>}{p.delivery_days!=null&&<span>{p.delivery_days} day delivery</span>}{p.warranty&&<span>{p.warranty} warranty</span>}</div>
            <div className="offer-card-bottom"><div><strong>{p.source_type==='web_result'?'Price unavailable':format(p)}</strong>{lowest.has(p.url??p.name+p.retailer)&&<span className="lowest-badge">LOWEST</span>}<small>{p.source_type==='web_result'?'Website page · no verified price':p.id&&score(p.id)?`Value score ${Math.round(score(p.id).score*100)}`:p.source_type.startsWith('live_')?'Retailer offer · verify before purchase':'Stored offer'}</small></div>
              <div className="offer-links">{retailerLink&&<a className="retailer-button" href={retailerLink.url} target="_blank" rel="noopener noreferrer" onClick={e=>e.stopPropagation()} aria-label={retailerLink.label}>{retailerLink.label} <ExternalLink size={14}/></a>}{shoppingLink&&<a className="retailer-button" href={shoppingLink} target="_blank" rel="noopener noreferrer" onClick={e=>e.stopPropagation()} aria-label="Open Google Shopping">Google Shopping <ExternalLink size={14}/></a>}</div>
            </div>
          </div>
        </article>;
      })}</div>}
      {similar.length>0&&<section className="content"><div className="section-title"><div><div className="eyebrow">ALSO FOUND ON OTHER SITES</div><h2>Similar products</h2></div><span className="result-count">{similar.length} product(s)</span></div><div className="offer-grid">{similar.map(s=><article className="offer-card" key={s.product_id??s.url} onClick={()=>{const k=s.product_id!=null?'id:'+s.product_id:s.name.toLowerCase().replace(/[^a-z0-9]+/g,' ').trim();setGroupView(groups.get(k)??[s as Product]);}}><div className="offer-card-content"><div className="offer-card-top"><span className="product-tag">ALTERNATIVE</span>{s.rating&&<span className="card-rating">★ {s.rating}</span>}</div><h3>{s.name}</h3><div className="card-retailer">from {s.retailer} · {s.sellers} seller{s.sellers>1?'s':''}</div><div className="offer-card-bottom"><div><strong>{format(s)}</strong><small>lowest found price</small></div>{dealUrl(s as Product)&&<a className="retailer-button" href={dealUrl(s as Product)} target="_blank" rel="noreferrer" onClick={e=>e.stopPropagation()}>View deal <ExternalLink size={14}/></a>}</div></div></article>)}</div></section>}
      {groupView&&<section className="detail"><div className="detail-heading"><div><div className="eyebrow">ALL RETAILERS · {groupView.length} SELLER{groupView.length>1?'S':''}</div><h3>{groupView[0].name}</h3><p>Every store found selling this product, sorted by price. Open a retailer site to verify current price and stock.</p></div><button className="ghost" onClick={()=>setGroupView(null)}>Close</button></div>{[...groupView].sort((a,b)=>a.price-b.price).map((p,i)=><a key={p.url??i} className="seller-row" href={dealUrl(p)} target="_blank" rel="noreferrer"><span className="seller-rank">{i+1}</span><span className="seller-name">{p.retailer}{i===0&&groupView.length>1&&<span className="lowest-badge">LOWEST</span>}</span><span className="seller-price"><strong>{format(p)}</strong>{p.rating&&<small>★ {p.rating}{p.review_count?` (${p.review_count})`:''}</small>}</span><span className="seller-link">{dealUrl(p)?<>Visit site <ExternalLink size={13}/></>:'Direct retailer link unavailable'}</span></a>)}</section>}
      {selected&&<section className="detail"><div className="detail-heading"><div><div className="eyebrow">OFFER DETAILS</div><h3>{selected.name}</h3><p>{selected.retailer} · {format(selected)}</p></div><button className="iconbutton" onClick={refreshHistory} title="Record current stored price"><RefreshCw size={16}/></button></div><div className="detail-grid"><div><h4><Clock3 size={15}/> Price history</h4>{history.length?history.map((x:any,i:number)=><p className="history" key={i}>{new Date(x.observed_at).toLocaleString()} <b>{new Intl.NumberFormat('en-IN',{style:'currency',currency:x.currency||selected.currency}).format(x.price)}</b></p>):<p className="muted">No snapshots yet.</p>}<p className="muted">Snapshots record stored prices when an offer is imported or refreshed; they are not retailer polling.</p></div><div><h4><Sparkles size={15}/> Review signals</h4><p className="reviewstate">{reviews?.method?.replaceAll('_',' ')||'Review analysis'}</p><p className="muted">{reviews?.positive_count||0} positive signals · {reviews?.negative_count||0} concern signals</p>{reviews?.negative_examples?.map((x:string,i:number)=><p className="quote" key={i}>“{x}”</p>)}</div></div></section>}
    </section>
    {aiComparison&&<section className="content ai-comparison"><div className="eyebrow">AI MODEL COMPARISON · {aiComparison.model||'Automatic'}</div>{aiComparison.error?<p className="error">{aiComparison.error}</p>:<><h2>{aiComparison.offer?.title||'AI comparison complete'}</h2>{aiComparison.offer&&<p>{aiComparison.offer.source} · {aiComparison.offer.price_text||`${aiComparison.offer.currency} ${aiComparison.offer.price}`} · <a href={aiComparison.offer.redirect_url||aiComparison.offer.link} target="_blank" rel="noreferrer">View retailer offer</a></p>}<p>{aiComparison.recommendation||aiComparison.status}</p><div className="ai-research"><h3>Product details from global search</h3>{aiComparison.details.length>0?<ul>{aiComparison.details.map((item:any,index:number)=><li key={`${item.source_id}:${index}`}>{item.detail} <a href={item.source_url} target="_blank" rel="noreferrer">{item.source_site||'Source'}</a></li>)}</ul>:<p className="muted">No supported details were found in the selected global search results.</p>}{aiComparison.details.length===0&&aiComparison.researchSources.length>0&&<p className="research-links">Sources: {aiComparison.researchSources.map((source:any,index:number)=><React.Fragment key={source.source_id}>{index>0?' · ':''}<a href={source.url} target="_blank" rel="noreferrer">{source.site||source.title}</a></React.Fragment>)}</p>}</div></>}</section>}

    <footer><span>PricePilot AI</span><span>Stored offers are not live quotes · AI output is advisory</span></footer></main>;
}
createRoot(document.getElementById('root')!).render(<App/>);
