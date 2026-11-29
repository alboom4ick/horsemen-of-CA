import {useEffect, useState} from "react";
import {restart} from "../app/controller";
import {useStore} from "../store/store";
import {Mark} from "./Brand";
import {History} from "./History";
import {Icon} from "./Icon";

const KEY = "wf.sidebar.collapsed";
const saved = () => { try { return localStorage.getItem(KEY) === "1"; } catch { return false; } };

/** Left column: brand, New chat, and every past chat. Desktop: pinned, collapsible to an icon rail (remembered).
    Phones: a drawer over the page, opened from the top bar; `historyOpen` is its open flag, so opening a chat or
    starting a new one closes it (both already reset that flag). */
export function Sidebar() {
  const [collapsed, setCollapsed] = useState(saved);
  const open = useStore(s => s.historyOpen);
  const toggle = () => setCollapsed(c => { try { localStorage.setItem(KEY, c ? "0" : "1"); } catch { /* private mode */ } return !c; });
  const close = () => useStore.setState({historyOpen: false});
  useEffect(() => {
    if (!open) return;
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") { e.stopPropagation(); close(); } };
    document.addEventListener("keydown", esc, true);
    return () => document.removeEventListener("keydown", esc, true);
  }, [open]);
  const rail = collapsed && !open;   // the phone drawer always shows the full list
  return (
    <>
      <nav className={"sidebar" + (rail ? " collapsed" : "") + (open ? " open" : "")} aria-label="Chats">
        <div className="sb-head">
          <div className="brand"><div className="logo"><Mark /></div><span>wonderflow</span></div>
          <button type="button" className="sb-btn sb-toggle" onClick={toggle} title={collapsed ? "Open sidebar" : "Close sidebar"} aria-label={collapsed ? "Open sidebar" : "Close sidebar"} aria-expanded={!collapsed}>
            <Icon name="sidebar" />
          </button>
          <button type="button" className="sb-btn sb-close" onClick={close} aria-label="Close chats">×</button>
        </div>
        {rail
          ? <div className="sb-rail">
              <button type="button" className="sb-btn" title="New chat" aria-label="New chat" onClick={() => restart()}><Icon name="plus" /></button>
              <button type="button" className="sb-btn" title="Search chats" aria-label="Search chats" onClick={toggle}><Icon name="search" /></button>
            </div>
          : <History />}
      </nav>
      <div className={"sb-scrim" + (open ? " show" : "")} onClick={close} aria-hidden="true" />
    </>
  );
}
