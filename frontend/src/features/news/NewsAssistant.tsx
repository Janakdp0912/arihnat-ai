import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent, type ReactNode } from 'react'
import { api, formatDate } from '../../shared/api'
import ImpactChip from '../../shared/ImpactChip'
import type { AssistantStory, AssistantTurn } from '../../shared/types'

interface Message {
  role: 'user' | 'assistant'
  text: string
  stories?: AssistantStory[]
  notes?: string[]
  error?: boolean
}

interface Props {
  market: string
  aiEnabled: boolean
  onOpenStory: (id: number) => void
}

const CHAT_KEY = 'ari-desk-assistant-chat'
const MAX_MESSAGES = 30
const MAX_LENGTH = 1500
const SUGGESTIONS = [
  'What is the Nifty at today?',
  'Reliance share price',
  'What is a buyback and why do stocks react to it?',
  'What drives the IT services sector?',
  'How do I read a quarterly results announcement?',
]

/** **bold** inside one line of text. Anything else stays plain text. */
function inline(text: string): ReactNode[] {
  return text.split(/(\*\*[^*]+\*\*)/g).map((part, index) =>
    part.startsWith('**') && part.endsWith('**') && part.length > 4
      ? <strong key={index}>{part.slice(2, -2)}</strong>
      : part,
  )
}

/**
 * The assistant's reply: paragraphs, "- " bullet lines and **bold**. Built from
 * React elements (never raw HTML), so a reply cannot inject markup.
 */
function ChatText({ text }: { text: string }) {
  const blocks: ReactNode[] = []
  let bullets: string[] = []
  const flush = () => {
    if (bullets.length) {
      const items = bullets
      blocks.push(<ul key={`ul-${blocks.length}`}>{items.map((b, i) => <li key={i}>{inline(b)}</li>)}</ul>)
      bullets = []
    }
  }
  for (const raw of text.split('\n')) {
    const line = raw.trim()
    const bullet = /^[-•*]\s+(.*)$/.exec(line)
    if (bullet) {
      bullets.push(bullet[1])
    } else {
      flush()
      if (line) blocks.push(<p key={`p-${blocks.length}`}>{inline(line)}</p>)
    }
  }
  flush()
  return <div className="assistant-text">{blocks}</div>
}

function readChat(): Message[] {
  try {
    const raw = sessionStorage.getItem(CHAT_KEY)
    const parsed = raw ? (JSON.parse(raw) as Message[]) : []
    return Array.isArray(parsed) ? parsed.slice(-MAX_MESSAGES) : []
  } catch {
    return []
  }
}

// A markets chat assistant: ask anything about share prices, companies,
// sectors, trading or the market. Prices come from a live quote lookup; the
// rest is the AI's own knowledge. It never changes the news feed.
export default function NewsAssistant({ market, aiEnabled, onOpenStory }: Props) {
  const [messages, setMessages] = useState<Message[]>(() => readChat())
  const [draft, setDraft] = useState('')
  const [busy, setBusy] = useState(false)
  const logRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    try {
      sessionStorage.setItem(CHAT_KEY, JSON.stringify(messages.slice(-MAX_MESSAGES)))
    } catch { /* storage full or blocked: the chat still works */ }
    logRef.current?.scrollTo({ top: logRef.current.scrollHeight, behavior: 'smooth' })
  }, [messages])

  async function send(text: string) {
    const message = text.trim().slice(0, MAX_LENGTH)
    if (!message || busy) return
    const history: AssistantTurn[] = messages
      .filter((m) => !m.error)
      .slice(-8)
      .map((m) => ({ role: m.role, text: m.text }))
    setMessages((prev) => [...prev, { role: 'user', text: message }])
    setDraft('')
    setBusy(true)
    try {
      const result = await api.ask(message, history, null, market)
      setMessages((prev) => [...prev, {
        role: 'assistant', text: result.reply, stories: result.stories, notes: result.notes,
      }])
    } catch (error) {
      setMessages((prev) => [...prev, {
        role: 'assistant', text: (error as Error).message, error: true,
      }])
    } finally {
      setBusy(false)
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    void send(draft)
  }

  function clearChat() {
    setMessages([])
    setDraft('')
  }

  // Enter sends; Shift+Enter adds a new line.
  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault()
      void send(draft)
    }
  }

  return (
    <section className="assistant" aria-label="Markets assistant">
      <div className="assistant-head">
        <div>
          <strong>Markets assistant</strong>
          <span>Ask about share prices, companies, sectors, trading or the market.</span>
        </div>
      </div>

      {messages.length > 0 && (
        <div className="assistant-log" ref={logRef} aria-live="polite">
          {messages.map((m, index) => (
            <div key={index} className={`assistant-msg assistant-${m.role}${m.error ? ' assistant-error' : ''}`}>
              {m.role === 'assistant' && !m.error ? <ChatText text={m.text} /> : <p>{m.text}</p>}
              {m.notes?.map((note) => <p key={note} className="assistant-note">{note}</p>)}
              {m.stories && m.stories.length > 0 && (
                <ul className="assistant-stories">
                  {m.stories.map((story) => (
                    <li key={story.id}>
                      <button type="button" onClick={() => onOpenStory(story.id)}>
                        <span className="assistant-ref">[{story.n}]</span>
                        <span className="assistant-story-title">{story.title}</span>
                        <span className="assistant-story-meta">
                          {story.source_name} · {formatDate(story.published_at)}
                          {story.sentiment && ` · ${story.sentiment}`}
                        </span>
                        <ImpactChip impact={story.impact} compact />
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          ))}
          {busy && <div className="assistant-msg assistant-assistant assistant-typing">Thinking…</div>}
        </div>
      )}

      {messages.length === 0 && (
        <div className="assistant-suggestions">
          {SUGGESTIONS.map((text) => (
            <button
              key={text}
              type="button"
              className="chip keyword-chip"
              onClick={() => void send(text)}
              disabled={busy || !aiEnabled}
            >
              {text}
            </button>
          ))}
        </div>
      )}

      <form onSubmit={submit}>
        <textarea
          className="search assistant-input"
          value={draft}
          rows={1}
          maxLength={MAX_LENGTH}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={onKeyDown}
          placeholder={aiEnabled
            ? 'Ask anything about stocks, prices, sectors or trading… (Enter to send, Shift+Enter for a new line)'
            : 'Add an AI key to use the assistant'}
          aria-label="Message the markets assistant"
          disabled={busy || !aiEnabled}
        />
        <button className="btn btn-primary btn-small" type="submit" disabled={busy || !aiEnabled || !draft.trim()}>
          {busy ? 'Thinking…' : 'Send'}
        </button>
        {(messages.length > 0 || draft) && (
          <button
            type="button"
            className="btn btn-ghost btn-small"
            onClick={clearChat}
            disabled={busy}
            title="Delete this conversation (the news filter stays as it is)"
          >
            Clear
          </button>
        )}
      </form>
      <p className="browse-preference-note">
        Prices are live quotes from Yahoo Finance (can be ~15 minutes delayed; last close when the
        market is shut). Everything else is the AI&apos;s general knowledge and can be out of date.
        For information only, not investment advice.
      </p>
    </section>
  )
}
