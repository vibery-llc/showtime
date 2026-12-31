import React, {useState} from 'react'
import {createRoot} from 'react-dom/client'
import {isEventFrame, type ApprovalRequestEvent, type ApprovalResolveParams, type EventFrame} from '@vibery-llc/core-ai/gateway'
import {DecisionButton} from '@vibery-llc/core-ui'

type Verdict = {
  action:'show'|'hold'|'conceal'
  prompt:boolean
  current:{surface:number, revision:number}|null
}
declare const REPLAYS: Verdict[][]
const names = ['Studio terminal','Pull request #11','Inbox in the same tab','Studio test results',
  'Archive terminal','Archive terminal update','Key printed in terminal','Pull request #12']
const labels = {show:'Would show', hold:'Would hold', conceal:'Would conceal'}
const icons = {show:'↗', hold:'Ⅱ', conceal:'×'}

// The rehearsal uses a single fixed exception and never sends gateway messages.
function request(index:number): EventFrame {
  const payload:ApprovalRequestEvent = {
    requestId:'archive-' + index, sessionKey:'rehearsal', command:'workspace.allow',
    args:['archive','terminal'], timestamp:Date.now(),
  }
  return {type:'event', event:'approval.request', payload}
}

function Panel() {
  const [approved, setApproved] = useState(false)
  const [index, select] = useState(4)
  const [declined, setDeclined] = useState(false)
  const events = REPLAYS[Number(approved)]
  const item = events[index]
  const questions = events.filter(e=>e.prompt).length
  const frame = item.prompt && !declined ? request(index) : null
  const approval:ApprovalRequestEvent|undefined = frame && isEventFrame(frame) &&
    frame.event === 'approval.request' ? frame.payload : undefined
  function respond(answer:ApprovalResolveParams) {
    if (answer.requestId !== approval?.requestId) return
    if (answer.approved) setApproved(true)
    else setDeclined(true)
  }
  const picture = item.current ? names[events.findIndex((e, i) => i <= index && e.action === 'show' &&
    e.current?.surface === item.current?.surface && e.current?.revision === item.current?.revision)] : 'Blank'
  return <main>
    <header><strong>SHOWTIME</strong><span>Director rehearsal</span><small>● &nbsp; OFF AIR</small></header>
    <h1>What would viewers see?</h1>
    <p>Replay sample activity. Nothing connects to OBS or changes your saved rules.</p>
    <section>
      <nav aria-label="Sample activity">{events.map((e,i) =>
        <button key={i} aria-current={index === i} onClick={() => select(i)}>
          <b>{String(i+1).padStart(2,'0')}</b>{names[i]}
          <em className={e.action}>{icons[e.action]} {e.action}</em>
        </button>)}</nav>
      <article aria-live="polite">
        <small>SIMULATED OUTPUT</small>
        <h2>{picture}</h2>
        <strong className={item.action}>{labels[item.action]}</strong>
        <p>{item.action === 'show' ? 'The project and content type are in scope.' :
          item.action === 'conceal' ? 'Sensitive content replaced the previous picture. No question needed.' :
          'Keep the last safe frame. Archive terminals are outside this rehearsal’s scope.'}</p>
        {approval ? <div className="question">
          <h3>Include Archive terminals?</h3>
          <p>Try the entire replay with this category allowed.</p>
          <DecisionButton label="Include in replay" icon="✓" agentColor="#36c4ae" celebrate={false}
            onClick={()=>respond({requestId:approval.requestId,approved:true})}/>
          <DecisionButton label="Keep private" variant="secondary"
            onClick={()=>respond({requestId:approval.requestId,approved:false})}/>
        </div> : item.action === 'hold' && <p>Repeated requests stay quiet.</p>}
      </article>
    </section>
    <footer><span>{questions} {questions === 1 ? 'question' : 'questions'} across {events.length} events</span>
      <button onClick={()=>{setApproved(false);setDeclined(false);select(4)}}>Reset rehearsal</button></footer>
  </main>
}
createRoot(document.getElementById('root')!).render(<Panel/>)
