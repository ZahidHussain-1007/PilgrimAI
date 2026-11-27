import { useEffect, useRef } from "react"
import type { Message } from "../../types/message"
import { MessageBubble } from "./MessageBubble"
import { TypingIndicator } from "./TypingIndicator"

export function MessageList({ messages, loading, onFollowUp }: { messages: Message[]; loading: boolean; onFollowUp: (question: string) => void }) {
  const viewRef = useRef<HTMLDivElement>(null)
  // Only auto-follow when the reader is already at the bottom. Someone who has
  // scrolled up to re-read an answer is left exactly where they are.
  const pinnedRef = useRef(true)

  const handleScroll = () => {
    const el = viewRef.current
    if (!el) return
    const distanceFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight
    pinnedRef.current = distanceFromBottom < 120
  }

  useEffect(() => {
    const el = viewRef.current
    if (!el) return
    if (!pinnedRef.current) return
    // "instant" avoids animating through the whole transcript on a long reply
    el.scrollTo({ top: el.scrollHeight, behavior: "instant" as ScrollBehavior })
  }, [messages, loading])

  return (
    <div className="conversation-view" ref={viewRef} onScroll={handleScroll} aria-live="polite">
      {messages.map((message) => <MessageBubble key={message.id} message={message} onFollowUp={onFollowUp}/>)}
      {loading && <TypingIndicator/>}
    </div>
  )
}
