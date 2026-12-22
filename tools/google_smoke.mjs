// One request, only when explicitly invoked on the google-pilot Preview build.
if (process.env.VERCEL_ENV !== 'preview' || process.env.VERCEL_GIT_COMMIT_REF !== 'google-pilot' || process.env.VERCEL_GIT_COMMIT_MESSAGE !== '[pilot] Run one Gemini check') {
  console.log('GOOGLE_SMOKE skipped_wrong_environment');
  process.exit(0);
}
const key=process.env.GOOGLE_API_KEY;
const model=process.env.GOOGLE_DECISION_MODEL ?? '';
if (!key || !/^[A-Za-z0-9_.-]{1,90}$/.test(model)) {
  console.log('GOOGLE_SMOKE '+JSON.stringify({configured_key:Boolean(key),configured_model:Boolean(model),passed:false}));
  process.exit(0);
}
const expected={'お問い合わせ概要':'subject','ご相談の詳細':'message'};
const prompt={task:'Return a JSON object mapping every label to a unique field code. Use null when unsure. Do not invent keys.',labels:Object.keys(expected),allowed_codes:['company','name','email','subject','message']};
const payload={contents:[{parts:[{text:JSON.stringify(prompt)}]}],generationConfig:{temperature:0,maxOutputTokens:256,responseMimeType:'application/json'}};
const start=performance.now();
try {
  const r=await fetch('https://generativelanguage.googleapis.com/v1beta/models/'+model+':generateContent',{method:'POST',headers:{'Content-Type':'application/json','x-goog-api-key':key},redirect:'error',signal:AbortSignal.timeout(12_000),body:JSON.stringify(payload)});
  const elapsed_ms=Math.round(performance.now()-start);
  if (!r.ok) {
    console.log('GOOGLE_SMOKE '+JSON.stringify({http:r.status,elapsed_ms,passed:false}));
  } else {
    const j=await r.json(), c=j.candidates?.[0], u=j.usageMetadata??{};
    let out={};
    try{out=JSON.parse(c?.content?.parts?.[0]?.text ?? '{}') ?? {};}catch{}
    const passed=c?.finishReason==='STOP' && Object.keys(out).length===2 && Object.entries(expected).every(([k,v])=>out[k]===v);
    console.log('GOOGLE_SMOKE '+JSON.stringify({http:r.status,elapsed_ms,passed,input_tokens:u.promptTokenCount??null,output_tokens:u.candidatesTokenCount??null,reasoning_tokens:u.thoughtsTokenCount??null,total_tokens:u.totalTokenCount??null}));
  }
} catch(e) { console.log('GOOGLE_SMOKE '+JSON.stringify({passed:false,kind:e?.name==='TimeoutError'?'timeout':'connection_error',elapsed_ms:Math.round(performance.now()-start)})); }
