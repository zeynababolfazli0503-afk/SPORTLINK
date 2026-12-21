import type { ReactNode } from 'react';

interface StateBoxProps {
  title: string;
  description?: string;
  actions?: ReactNode;
  role?: 'status' | 'alert';
}

export function StateBox({ title, description, actions, role }: StateBoxProps) {
  return (
    <div className="state-box" role={role}>
      <h2>{title}</h2>
      {description ? <p>{description}</p> : null}
      {actions ? (
        <div style={{ display: 'flex', gap: '0.75rem', flexWrap: 'wrap', justifyContent: 'center' }}>
          {actions}
        </div>
      ) : null}
    </div>
  );
}
