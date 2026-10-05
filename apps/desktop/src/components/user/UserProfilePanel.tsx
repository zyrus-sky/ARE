import { useState } from 'react';
import { ExternalLink } from 'lucide-react';
import { Dialog } from '../ui/Dialog';
import { btn, input, label } from '../data-sources/styles';
import { useUserStore, type UserSector } from '../../stores/UserStore';

const SECTORS: { value: UserSector; label: string }[] = [
  { value: 'general', label: 'General research' },
  { value: 'environmental', label: 'Environmental / EIA' },
  { value: 'medical', label: 'Medical / clinical' },
  { value: 'psychology', label: 'Psychology' },
  { value: 'finance', label: 'Finance / economics' },
  { value: 'social_science', label: 'Social science' },
  { value: 'data_science', label: 'Data science' },
];

export function UserProfilePanel() {
  const {
    displayName, email, avatarUrl, githubUrl, role, sector, initials,
    isProfileOpen, closeProfile,
    setDisplayName, setEmail, setAvatarUrl, setGithubUrl, setRole, setSector,
  } = useUserStore();

  const [localName, setLocalName] = useState(displayName);
  const [localEmail, setLocalEmail] = useState(email);
  const [localAvatar, setLocalAvatar] = useState(avatarUrl);
  const [localGithub, setLocalGithub] = useState(githubUrl);
  const [localRole, setLocalRole] = useState(role);
  const [localSector, setLocalSector] = useState<UserSector>(sector);
  const [saved, setSaved] = useState(false);

  if (!isProfileOpen) return null;

  const handleSave = () => {
    setDisplayName(localName.trim() || 'Researcher');
    setEmail(localEmail.trim());
    setAvatarUrl(localAvatar.trim());
    setGithubUrl(localGithub.trim());
    setRole(localRole.trim());
    setSector(localSector);
    setSaved(true);
    setTimeout(() => { setSaved(false); closeProfile(); }, 600);
  };

  return (
    <Dialog title="Profile" context="Kept on this computer (browser storage); nothing is sent anywhere" onClose={closeProfile} width={440}
      footer={<>
        {saved && <span style={{ fontSize: 12.5, color: 'var(--success)', marginRight: 'auto' }}>Saved</span>}
        <button style={btn()} onClick={closeProfile}>Cancel</button>
        <button style={btn('primary')} onClick={handleSave}>Save</button>
      </>}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginBottom: 16 }}>
        <div style={{ width: 44, height: 44, borderRadius: '50%', flexShrink: 0, overflow: 'hidden', display: 'flex', alignItems: 'center', justifyContent: 'center',
                      background: 'var(--surface-3)', border: '1px solid var(--line-strong)', fontSize: 16, fontWeight: 600, color: 'var(--text-2)' }}>
          {localAvatar
            ? <img src={localAvatar} alt="" style={{ width: '100%', height: '100%', objectFit: 'cover' }} onError={() => setLocalAvatar('')} />
            : initials}
        </div>
        <div style={{ minWidth: 0 }}>
          <div style={{ fontSize: 14, fontWeight: 600, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{localName || 'Researcher'}</div>
          <div style={{ fontSize: 12.5, color: 'var(--text-3)' }}>{localRole || 'No role set'}</div>
        </div>
      </div>
      <div style={{ display: 'grid', gap: 12 }}>
        <Field label="Display name"><input name="userprofile-your-name" style={input} value={localName} onChange={e => setLocalName(e.target.value)} placeholder="Your name" /></Field>
        <Field label="Email"><input name="userprofile-you-institution-edu" style={input} type="email" value={localEmail} onChange={e => setLocalEmail(e.target.value)} placeholder="you@institution.edu" /></Field>
        <Field label="Role or title"><input name="userprofile-research-scientist" style={input} value={localRole} onChange={e => setLocalRole(e.target.value)} placeholder="Research scientist" /></Field>
        <Field label="Main field">
          <select name="userprofile-localsector" style={input} value={localSector} onChange={e => setLocalSector(e.target.value as UserSector)}>
            {SECTORS.map(s => <option key={s.value} value={s.value}>{s.label}</option>)}
          </select>
        </Field>
        <Field label="GitHub profile">
          <div style={{ display: 'flex', gap: 6 }}>
            <input name="userprofile-https-github-com-username" style={input} value={localGithub} onChange={e => setLocalGithub(e.target.value)} placeholder="https://github.com/username" />
            {localGithub && <a href={localGithub} target="_blank" rel="noreferrer" style={{ ...btn(), width: 30, padding: 0, flexShrink: 0 }} aria-label="Open GitHub profile"><ExternalLink size={13} /></a>}
          </div>
        </Field>
        <Field label="Avatar image URL"><input name="userprofile-https-avatar-png" style={input} value={localAvatar} onChange={e => setLocalAvatar(e.target.value)} placeholder="https://…/avatar.png" /></Field>
      </div>
    </Dialog>
  );
}

function Field({ label: text, children }: { label: string; children: React.ReactNode }) {
  return <div><span style={label}>{text}</span>{children}</div>;
}
