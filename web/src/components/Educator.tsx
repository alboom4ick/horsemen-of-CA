import {useEffect, useRef, useState} from "react";
import {api} from "../lib/api";
import {badgeText, forgetToken, readToken, saveToken} from "../lib/educator";
import {useStore} from "../store/store";

/** On start: ask the server what this browser's educator token is worth. */
export async function loadEducator() {
  const token = readToken();
  if (!token) return;
  try {
    const me = await api.educatorMe(token);
    if (me) useStore.setState({educator: me});
    else forgetToken();
  } catch { /* server unreachable: keep the token, show nothing for now */ }
}

/** Top-bar entry: the badge when verified or pending, otherwise "Verify as educator". */
export function EducatorButton() {
  const educator = useStore(s => s.educator);
  const text = badgeText(educator);
  if (text) {
    return <span className={"vbadge" + (educator?.status === "pending" ? " pending" : "")} title="Educator verification">{text}</span>;
  }
  return <button className="tbtn" title="Professors and experts: verify with your work email" onClick={() => useStore.setState({verifyOpen: true})}>Verify as educator</button>;
}

/** Small inline badge for study flows made in this browser by a verified educator. */
export function AuthorBadge() {
  const educator = useStore(s => s.educator);
  if (educator?.status !== "verified") return null;
  return <span className="vbadge small" title="Made by a verified educator">{badgeText(educator)}</span>;
}

type Step = {k: "email"} | {k: "code"; request: string; email: string; review: boolean; institution: string | null} | {k: "done"};

export function VerifyDialog() {
  const open = useStore(s => s.verifyOpen), educator = useStore(s => s.educator);
  const [step, setStep] = useState<Step>({k: "email"});
  const [email, setEmail] = useState(""), [code, setCode] = useState("");
  const [busy, setBusy] = useState(false), [err, setErr] = useState("");
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => { if (open) { setStep({k: "email"}); setCode(""); setErr(""); } }, [open]);
  useEffect(() => { input.current?.focus(); }, [open, step.k]);
  if (!open) return null;
  const close = () => useStore.setState({verifyOpen: false});

  const sendCode = async () => {
    setBusy(true); setErr("");
    try {
      const r = await api.educatorStart(email);
      setStep({k: "code", request: r.request, email: email.trim(), review: r.kind === "review", institution: r.institution});
      setCode("");
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  const checkCode = async () => {
    if (step.k !== "code") return;
    setBusy(true); setErr("");
    try {
      const r = await api.educatorCheck(step.request, code);
      saveToken(r.token);
      useStore.setState({educator: {status: r.status, institution: r.institution}});
      setStep({k: "done"});
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };

  return (
    <div className="vmodal" role="dialog" aria-modal="true" aria-labelledby="vtitle" onKeyDown={e => { if (e.key === "Escape") close(); }}>
      <div className="vcard">
        <h3 id="vtitle">Verify as an educator</h3>
        {step.k === "email" && (
          <form onSubmit={e => { e.preventDefault(); if (!busy) sendCode(); }}>
            <p>Professors and domain experts can verify with their <b>work or institutional email</b>. Study flows you make
              then show <b>✔ Verified</b> with your institution. Your name is never shown.</p>
            <input ref={input} type="email" autoComplete="email" placeholder="name@university.edu" value={email} onChange={e => setEmail(e.target.value)} required />
            <div className="vrow"><button type="button" className="tbtn" onClick={close}>Cancel</button>
              <button type="submit" className="tbtn on" disabled={busy || !email.includes("@")}>{busy ? "Sending…" : "Send code"}</button></div>
          </form>
        )}
        {step.k === "code" && (
          <form onSubmit={e => { e.preventDefault(); if (!busy) checkCode(); }}>
            <p>We sent a code to <b>{step.email}</b>. It can take a minute to arrive; check spam too.</p>
            {step.review
              ? <p className="vnote">This address isn't on our university list, so after the code we'll review it by hand before the badge appears.</p>
              : <p className="vnote">Institution: <b>{step.institution}</b></p>}
            <input ref={input} inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]*" placeholder="6-digit code" value={code}
              onChange={e => setCode(e.target.value.replace(/\D/g, "").slice(0, 10))} required />
            <div className="vrow"><button type="button" className="tbtn" onClick={() => setStep({k: "email"})}>Use another email</button>
              <button type="submit" className="tbtn on" disabled={busy || code.length < 4}>{busy ? "Checking…" : "Verify"}</button></div>
          </form>
        )}
        {step.k === "done" && (
          <div>
            <p>{educator?.status === "verified"
              ? <>You're verified. Your study flows show <span className="vbadge small">{badgeText(educator)}</span></>
              : <>Thanks — your email is confirmed and waiting for review. The badge appears once it's approved.</>}</p>
            <div className="vrow"><button className="tbtn on" onClick={close}>Done</button></div>
          </div>
        )}
        {err && <p className="verr" role="alert">{err}</p>}
      </div>
    </div>
  );
}
