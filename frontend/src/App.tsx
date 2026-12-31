import React, { useState, useEffect } from 'react';
import { api } from './services/api';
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

const PUBLIC_DEMO = import.meta.env.VITE_PUBLIC_DEMO === 'true';

export const App: React.FC = () => {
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
  }, []);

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
