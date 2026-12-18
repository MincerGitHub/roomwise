import React from 'react';import ReactDOM from 'react-dom/client';import App from './App';import './style.css';import './polish.css';import './workbench.css';
import './workspace-glass.css';
import './workspace-studio.css';
import './workspace-preview.css';
import './workspace-controls.css';
import './apple-glass.css';
import './surface-palette.css';
import './preview-layout.css';
import {installPressFeedback} from './pressFeedback';
installPressFeedback(document.getElementById('root')!);
ReactDOM.createRoot(document.getElementById('root')!).render(<React.StrictMode><App/></React.StrictMode>);

