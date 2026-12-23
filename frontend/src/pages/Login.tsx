import { useState } from "react";
import { ArrowRight, Building2, Eye, EyeOff, ShieldCheck } from "lucide-react";
import { useSession } from "../lib/context";
import { Btn, ErrorBox, Logo, useAction } from "../components/ui";

const ART_BARS = [34, 50, 42, 65, 58, 84, 74, 100];

export function Login() {
  const session = useSession();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const signIn = useAction();

  return (
    <div className="login-page">
      <div className="login-left">
        <Logo />
        <div className="login-form">
          <h1>Welcome back.</h1>
          <p>Sign in to manage employee compensation.</p>
          {session.error && <ErrorBox error={session.error} retry={session.retry} />}
          <form
            className="form-stack"
            onSubmit={(event) => {
              event.preventDefault();
              signIn.run(() => session.authenticate(email, password));
            }}
          >
            <label className="field">
              <span>Work email</span>
              <input
                type="email"
                autoComplete="username"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
              />
            </label>
            <label className="field">
              <span>Password</span>
              <div className="password-wrap">
                <input
                  required
                  autoComplete="current-password"
                  type={showPassword ? "text" : "password"}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                />
                <button
                  type="button"
                  aria-label={showPassword ? "Hide password" : "Show password"}
                  onClick={() => setShowPassword((x) => !x)}
                >
                  {showPassword ? <EyeOff size={18} /> : <Eye size={18} />}
                </button>
              </div>
            </label>
            <ErrorBox error={signIn.error} />
            <Btn type="submit" disabled={signIn.busy} className="btn-block">
              {signIn.busy ? "Signing in…" : "Sign in"}
              <ArrowRight size={18} />
            </Btn>
          </form>
          <div className="login-secure">
            <ShieldCheck size={16} /> Protected HR access
          </div>
        </div>
        <footer>© {new Date().getFullYear()} ACME</footer>
      </div>
      <div className="login-art" aria-hidden="true">
        <div className="login-orbits">
          <div />
          <div />
          <div />
        </div>
        <div className="login-art-inner">
          <div className="login-art-icon">
            <Building2 size={30} />
          </div>
          <h2>
            Compensation.
            <br />
            In focus.
          </h2>
          <p>One place to understand how your organization pays its people.</p>
          <div className="login-art-bars">
            {ART_BARS.map((height, i) => (
              <span key={i} style={{ height: height + "%" }} />
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
