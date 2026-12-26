import React from 'react';
import { Icon } from './Icon';

/** Warns when an answer includes records or figures that none of the sources returned. */
export const UnmatchedNotice: React.FC<{ mentions?: string[] }> = ({ mentions }) => {
  if (!mentions?.length) return null;
  return (
    <div className="notice notice--warn" role="alert">
      <Icon name="alert" size={14} />
      <div>
        The answer includes {mentions.length === 1 ? 'something' : `${mentions.length} things`} that no source returned:{' '}
        {mentions.join('; ')}. The local model can get details wrong; the records listed from the sources are the facts.
      </div>
    </div>
  );
};
