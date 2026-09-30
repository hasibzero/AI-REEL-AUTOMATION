import { Routes, Route } from 'react-router-dom'
import { Dashboard } from './pages/Dashboard'
import { Topics } from './pages/Topics'
import { Suggestions } from './pages/Suggestions'
import { Channels } from './pages/Channels'
import { Downloads } from './pages/Downloads'
import { TopicDetail } from './pages/TopicDetail'
import { StyleBibles } from './pages/StyleBibles'
import { Analytics } from './pages/Analytics'
import { Settings } from './pages/Settings'
import { Layout } from './components/Layout'

function App() {
  return (
    <Routes>
      <Route path="/" element={<Layout />}>
        <Route index element={<Dashboard />} />
        <Route path="topics" element={<Topics />} />
        <Route path="suggestions" element={<Suggestions />} />
        <Route path="channels" element={<Channels />} />
        <Route path="downloads" element={<Downloads />} />
        <Route path="topics/:id" element={<TopicDetail />} />
        <Route path="style-bibles" element={<StyleBibles />} />
        <Route path="analytics" element={<Analytics />} />
        <Route path="settings" element={<Settings />} />
      </Route>
    </Routes>
  )
}

export default App