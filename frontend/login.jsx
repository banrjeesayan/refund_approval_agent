import React, { useState } from "react";
import { request } from "./shared";

export function Login({ onLogin }) {
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState("");

    async function submit(event) {
        event.preventDefault();
        const fields = new FormData(event.currentTarget);
        setBusy(true);
        setError("");
        try {
            onLogin(await request("/auth/login", {
                username: fields.get("username"), password: fields.get("password"),
            }));
        } catch (problem) {
            setError(problem.message);
        } finally {
            setBusy(false);
        }
    }

    return <main className="login-layout">
        <section className="login-overview" aria-labelledby="login-brand">
            <span className="brand-mark" aria-hidden="true">R</span>
            <h1 id="login-brand">Refund Desk</h1>
            <p>Submit refund requests, review high-value drafts, and track every decision.</p>
            <dl>
                <div><dt>Support</dt><dd>Submit a request and follow its status.</dd></div>
                <div><dt>Finance</dt><dd>Review pending refunds and view decision history.</dd></div>
            </dl>
        </section>
        <section className="login-card" aria-labelledby="login-heading">
            <div><h2 id="login-heading">Sign in</h2><p>Use your support or finance account.</p></div>
            <form onSubmit={submit} aria-busy={busy}>
                <div className="field"><label htmlFor="login-username">Username</label>
                    <input id="login-username" name="username" autoComplete="username" maxLength={120} required disabled={busy} />
                </div>
                <div className="field"><label htmlFor="login-password">Password</label>
                    <input id="login-password" name="password" type="password" autoComplete="current-password" maxLength={256} required disabled={busy} />
                </div>
                {error && <p className="form-error" role="alert">{error}</p>}
                <button className="button primary" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
            </form>
        </section>
    </main>;
}
