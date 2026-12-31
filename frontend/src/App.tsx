import React, { useState, useEffect } from 'react';
import { api, setAuthToken } from './services/api';
import { User, SyncStatus } from './types';
import { Language } from './i18n/translations';

// Components
import { Navbar } from './components/Navbar';
import { DisclaimerBanner } from './components/DisclaimerBanner';

// Pages
import { LandingPage } from './pages/LandingPage';
import { DashboardPage } from './pages/DashboardPage';
import { OperatorWorkflow } from './pages/OperatorWorkflow';
import { SpecialistReview } from './pages/SpecialistReview';
import { TelemedicineQueue } from './pages/TelemedicineQueue';
import { ReferralManagement } from './pages/ReferralManagement';
import { OfflineSyncCenter } from './pages/OfflineSyncCenter';
import { SimulationCenter } from './pages/SimulationCenter';
import { ValidationCenter } from './pages/ValidationCenter';
import { ResearchLab } from './pages/ResearchLab';

const PUBLIC_DEMO = import.meta.env.VITE_PUBLIC_DEMO === 'true';

export const App: React.FC = () => {
  const [authMode, setAuthMode] = useState<'checking' | 'demo' | 'strict' | 'unavailable'>(PUBLIC_DEMO ? 'demo' : 'checking');
  const [signedIn, setSignedIn] = useState(false);
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [loginError, setLoginError] = useState('');
  const [loggingIn, setLoggingIn] = useState(false);
  const checkAuthMode = async () => {
    try {
      const health = await api.getHealth();
      if (health.auth_required) { setAuthToken(null); setAuthMode('strict'); }
      else setAuthMode('demo');
    } catch { setAuthMode('unavailable'); }
  };
  useEffect(() => { if (!PUBLIC_DEMO) void checkAuthMode(); }, []);
  const [activeTab, setActiveTab] = useState<string>('landing');
  const [theme, setTheme] = useState<'light' | 'dark'>('light');
  const [lang, setLang] = useState<Language>('en');
  const [selectedScreeningId, setSelectedScreeningId] = useState<string>('SCR-DEMO-03');
  const [selectedReferralId, setSelectedReferralId] = useState<string | null>(null);

  const [currentUser, setCurrentUser] = useState<User>({
    id: 1,
    username: 'operator_rampur',
    full_name: 'Sunita Devi (PHC Operator)',
    role: 'phc_operator',
    facility: 'PHC Rampur (Block A)',
    language: 'hi'
  });

  const [syncStatus, setSyncStatus] = useState<SyncStatus | null>(null);

  // Sync theme attribute on root element
  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme);
  }, [theme]);

  const toggleTheme = () => {
    setTheme(prev => (prev === 'light' ? 'dark' : 'light'));
  };

  // Initial user fetch & sync status
  useEffect(() => {
    if (authMode !== "demo" && !(authMode === "strict" && signedIn)) return;
    const init = async () => {
      try {
        const u = await api.getMe();
        if (u && u.username) setCurrentUser(u);
      } catch {
        // Fallback user initialized
      }
      try {
        const sync = await api.getSyncStatus();
        setSyncStatus(sync);
      } catch (err) {
        setSyncStatus(null);
        console.warn("Initial sync status check:", err);
      }
    };
    init();

    // Wait for each request to finish before scheduling the next poll.
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      try {
        const sync = await api.getSyncStatus();
        if (!stopped) setSyncStatus(sync);
      } catch {
        if (!stopped) setSyncStatus(null);
      } finally {
        if (!stopped) timer = setTimeout(poll, 10000);
      }
    };
    timer = setTimeout(poll, 10000);
    return () => { stopped = true; clearTimeout(timer); };
  }, [authMode, signedIn]);

  const handleSwitchRole = async (role: string) => {
    try {
      const res = await api.switchRole(role);
      setCurrentUser(res.user);
    } catch (err) {
      alert("Error switching role: " + err);
    }
  };

  const handleStartScreening = () => {
    setActiveTab('operator');
  };

  const handleSelectDemoCase = (screeningId: string) => {
    setSelectedScreeningId(screeningId);
    setActiveTab('specialist');
  };

  const handleSelectScreening = (screeningId: string) => {
    setSelectedScreeningId(screeningId);
    setActiveTab('specialist');
  };

  const handleScreeningCompleted = (screeningId: string) => {
    setSelectedScreeningId(screeningId);
    setActiveTab('specialist');
  };

  const handleReferralGenerated = (referralId: string) => {
    setSelectedReferralId(referralId);
    setActiveTab('referrals');
  };

  if (authMode === 'checking') return <main className="main-content"><section className="card">Checking research access…</section></main>;
  if (authMode === 'unavailable') return <main className="main-content"><section className="card"><h2>Research backend unavailable</h2><button className="btn btn-primary" onClick={() => void checkAuthMode()}>Retry</button></section></main>;
  if (authMode === 'strict' && !signedIn) return <main className="main-content"><DisclaimerBanner /><section className="card" style={{maxWidth:420,margin:'48px auto'}}>
    <h2>TRI-Netra research sign in</h2><p>Use an account provisioned by your local administrator. Research data only.</p>
    <form onSubmit={async e=>{e.preventDefault();setLoggingIn(true);setLoginError('');try{const result=await api.login(username,password,false);setCurrentUser(result.user);setSignedIn(true);setPassword('');}catch{setLoginError('Sign-in failed. Check your credentials and backend.');}finally{setLoggingIn(false);}}}>
      <label>Username<input className="form-input" autoComplete="username" required value={username} onChange={e=>setUsername(e.target.value)} /></label>
      <label>Password<input className="form-input" type="password" autoComplete="current-password" required value={password} onChange={e=>setPassword(e.target.value)} /></label>
      <button className="btn btn-primary" disabled={loggingIn} type="submit">Sign in</button>
      {loginError && <p role="alert">{loginError}</p>}
    </form></section></main>;
  return (
    <div className="app-container">
      {/* Top Clinical Safety Position Banner */}
      <DisclaimerBanner text={PUBLIC_DEMO ? 'Research / Demonstration Prototype — Synthetic cases only; untrained prototype model. No real patient data or diagnostic use. Evaluation metrics describe generated cases only; referrals are illustrative.' : undefined} />

      {/* Main Navbar */}
      <Navbar
        activeTab={activeTab}
        setActiveTab={setActiveTab}
        lang={lang}
        setLang={setLang}
        theme={theme}
        toggleTheme={toggleTheme}
        currentUser={currentUser}
        onSwitchRole={handleSwitchRole}
        syncStatus={syncStatus}
        strictAuth={authMode === "strict"}
        onSignOut={()=>{setAuthToken(null);setSignedIn(false);setActiveTab("landing");setSyncStatus(null);}}
      />

      {/* Main Content Router */}
      <main className="main-content">
        {activeTab === 'landing' && (
          <LandingPage
            onStartScreening={handleStartScreening}
            onSelectDemoCase={handleSelectDemoCase}
            lang={lang}
          />
        )}

        {activeTab === 'dashboard' && (
          <DashboardPage
            onStartScreening={handleStartScreening}
            onSelectScreening={handleSelectScreening}
            setActiveTab={setActiveTab}
            lang={lang}
          />
        )}

        {activeTab === 'operator' && PUBLIC_DEMO && (
          <section className="card" style={{ padding: '32px', margin: '24px 0' }}>
            <h2>Hosted screening demonstration</h2>
            <p>Explore the existing synthetic retinal cases, review images and AI evidence, and generate demonstration referrals. Real patient registration and image capture are available only in the local research installation.</p>
            <button className="btn btn-primary" onClick={() => handleSelectDemoCase('SCR-DEMO-03')}>Open synthetic screening case</button>
            <button className="btn btn-secondary" style={{ marginLeft: 12 }} onClick={() => setActiveTab('landing')}>All demo cases</button>
          </section>
        )}
        {activeTab === 'operator' && !PUBLIC_DEMO && (
          <OperatorWorkflow
            onScreeningCompleted={handleScreeningCompleted}
            lang={lang}
          />
        )}

        {activeTab === 'specialist' && (
          <SpecialistReview
            screeningId={selectedScreeningId}
            onReferralGenerated={handleReferralGenerated}
            lang={lang}
          />
        )}

        {activeTab === 'telemedicine' && (
          <TelemedicineQueue
            onSelectCase={handleSelectScreening}
            lang={lang}
          />
        )}

        {activeTab === 'referrals' && (
          <ReferralManagement
            selectedReferralId={selectedReferralId}
            lang={lang}
          />
        )}

        {activeTab === 'sync' && (
          <OfflineSyncCenter
            lang={lang}
          />
        )}

        {activeTab === 'simulation' && (
          <SimulationCenter
            lang={lang}
          />
        )}

        {activeTab === 'research' && <ResearchLab lang={lang} screeningId={selectedScreeningId} publicDemo={PUBLIC_DEMO} />}

        {activeTab === 'validation' && (
          <ValidationCenter
            lang={lang}
          />
        )}
      </main>
    </div>
  );
};

export default App;
