import { renderToStaticMarkup } from "react-dom/server"
import { describe, expect, it } from "vitest"
import { ChatWindow } from "../ChatWindow"
import type { Message } from "../../../types/message"

const messages: Message[] = [
  { id: "1", role: "user", content: "what are the darshan timings of sanghi temple" },
  { id: "2", role: "assistant", content: "Monday-Saturday: 8:00 AM - 1:00 PM." },
]

function render(props: Partial<Parameters<typeof ChatWindow>[0]> = {}) {
  return renderToStaticMarkup(
    <ChatWindow
      messages={messages}
      loading={false}
      error={null}
      send={() => {}}
      retry={() => {}}
      {...props}
    />,
  )
}

describe("ChatWindow layout", () => {
  it("keeps the transcript and the composer as separate blocks", () => {
    const html = render()
    // The composer must not be nested inside the scrolling transcript: if it
    // were, scrolling up would carry the input box off screen.
    const viewStart = html.indexOf('class="conversation-view"')
    const composerStart = html.indexOf('class="composer-wrap"')
    expect(viewStart).toBeGreaterThan(-1)
    expect(composerStart).toBeGreaterThan(viewStart)

    const transcript = html.slice(viewStart, composerStart)
    expect(transcript).not.toContain("composer-wrap")
    expect(transcript).not.toContain('class="composer"')
  })

  it("renders the composer even while the transcript is long", () => {
    const many: Message[] = Array.from({ length: 20 }, (_, i) => ({
      id: String(i),
      role: i % 2 === 0 ? "user" : "assistant",
      content: "x".repeat(300),
    }))
    const html = render({ messages: many })
    expect(html).toContain('class="composer-wrap"')
    expect((html.match(/message-row/g) || []).length).toBe(20)
  })

  it("keeps the composer on the empty welcome screen too", () => {
    const html = render({ messages: [] })
    expect(html).toContain('class="welcome-wrap"')
    expect(html).toContain('class="composer-wrap"')
  })
})
