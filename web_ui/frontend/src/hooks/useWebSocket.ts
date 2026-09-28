import { useEffect, useRef, useState, useCallback } from 'react'
import { createWebSocket } from '../lib/api'

export interface Topic {
  id: string
  niche: string
  topic_text: string
  platforms: string[]
  status: string
  priority: number
  worker_id: string | null
  created_at: string
  updated_at: string
  completed_at: string | null
  error_message: string | null
  gemini_used: boolean
  gemini_tokens: number
  output_path: string | null
}

export interface Scene {
  id: number
  topic_id: string
  scene_number: number
  prompt: string
  manual_style_prompt: string | null
  negative_prompt: string
  image_path: string | null
  narration_text: string
  audio_path: string | null
  duration_seconds: number | null
  transition_type: string
  caption_position: string
  word_timestamps: Array<{ word: string; start: number; end: number }>
}

export interface StyleBible {
  niche: string
  visual_identity: {
    palette: {
      primary: string[]
      accent: string[]
      background: string
    }
    materials: string[]
    lighting: string
    composition: string
    camera: string
  }
  character: {
    style: string
    consistency: string
    reference_images: string[]
  }
  typography: {
    fonts: {
      primary: string
      secondary: string
      accent: string
    }
    weights: number[]
    colors: {
      primary: string
      secondary: string
      accent: string
    }
    stroke: { width: number; color: string }
    placement_options: string[]
    animation: string
  }
  transitions: {
    default: string
    scene_types: Record<string, string>
  }
  audio: {
    music_style: string
    sfx: string[]
    volume: { music: number; sfx: number; voice: number }
  }
  platform_adjustments: Record<string, {
    safe_zone: { top: number; bottom: number; left: number; right: number }
    caption_style: string
  }>
}

export function useWebSocket(onMessage?: (data: any) => void) {
  const wsRef = useRef<WebSocket | null>(null)
  const [connected, setConnected] = useState(false)
  const reconnectTimeoutRef = useRef<NodeJS.Timeout>()

  const connect = useCallback(() => {
    if (wsRef.current?.readyState === WebSocket.OPEN) return

    const ws = createWebSocket()
    wsRef.current = ws

    ws.onopen = () => {
      setConnected(true)
      console.log('WebSocket connected')
    }

    ws.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data)
        onMessage?.(data)
      } catch (err) {
        console.error('WebSocket message parse error:', err)
      }
    }

    ws.onclose = () => {
      setConnected(false)
      console.log('WebSocket disconnected, reconnecting...')
      reconnectTimeoutRef.current = setTimeout(connect, 3000)
    }

    ws.onerror = (error) => {
      console.error('WebSocket error:', error)
    }
  }, [onMessage])

  useEffect(() => {
    connect()
    return () => {
      if (reconnectTimeoutRef.current) {
        clearTimeout(reconnectTimeoutRef.current)
      }
      wsRef.current?.close()
    }
  }, [connect])

  const send = useCallback((data: any) => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify(data))
    }
  }, [])

  return { connected, send }
}