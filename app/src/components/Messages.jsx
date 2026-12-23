import React, { useEffect, useRef, useState } from "react";
import { Mail } from "lucide-react";
import { errorMessage } from "../services/api";
import { asUtc } from "../lib/dates";

/** What a recruiter and a candidate wrote to each other about one application, with a box to answer. Opening it marks the
 *  other side's messages as read. `draft` lives with the parent, so closing this never loses what was typed.
 *  side: who is reading; other: the name shown for the other one; note: under the box; closed: why there is no box. */
export default function Messages({ side, other, load, send, draft, setDraft, note, closed, onRead, onSent, onNotice }) {
  const [list, setList] = useState(null);
  const [sending, setSending] = useState(false);
  const box = useRef(null);

  useEffect(() => {
    load().then((res) => { setList(res.data); onRead(); }, () => setList("error"));
  }, []);
  useEffect(() => {
    if (box.current) box.current.scrollTop = box.current.scrollHeight; // the newest is at the end
  }, [list]);

  const submit = async (e) => {
    e.preventDefault();
    setSending(true);
    try {
      const { data } = await send(draft);
      setList((l) => [...(Array.isArray(l) ? l : []), data]);
      setDraft("");
      onSent(data);
    } catch (err) {
      onNotice({ type: "error", text: errorMessage(err, "Couldn't send the message. Try again in a moment.") });
    } finally {
      setSending(false);
    }
  };

  return (
    <div className="msgs">
      {list === "error" ? <p className="msgs-note" role="alert">Couldn't load the messages. Close this and open it again.</p>
        : !list ? <p className="msgs-note">Loading messages…</p>
        : list.length > 0 && (
          <ol ref={box} tabIndex={0} aria-label={`Messages with ${other}`}>
            {list.map((m, i) => (
              <li key={i} className={m.from === side ? "own" : undefined}>
                <b>{m.from === side ? "You" : other}</b>{" "}
                <time dateTime={asUtc(m.at).toISOString()}>{asUtc(m.at).toLocaleString(undefined, { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" })}</time>
                <p>{m.text}</p>
              </li>
            ))}
          </ol>
        )}
      {closed ? <p className="msgs-note">{closed}</p> : (
        <form onSubmit={submit}>
          <label>{side === "candidate" ? "Your reply" : `Message to ${other}`}
            <textarea rows={3} maxLength={2000} required disabled={sending} value={draft} onChange={(e) => setDraft(e.target.value)} />
          </label>
          <p className="msgs-note">{note} {draft.length}/2000</p>
          <button type="submit" className={side === "candidate" ? "btn btn-primary btn-sm" : "bbtn go"} disabled={sending || !draft.trim()}>
            <Mail size={14} aria-hidden="true" />{sending ? "Sending…" : "Send"}</button>
        </form>
      )}
    </div>
  );
}
