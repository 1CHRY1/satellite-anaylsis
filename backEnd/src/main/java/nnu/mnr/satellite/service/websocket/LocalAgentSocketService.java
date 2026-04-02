package nnu.mnr.satellite.service.websocket;

import com.alibaba.fastjson2.JSONObject;
import lombok.extern.slf4j.Slf4j;
import nnu.mnr.satellite.nettywebsocket.annotations.*;
import nnu.mnr.satellite.nettywebsocket.annotations.PathParam;
import nnu.mnr.satellite.nettywebsocket.socket.Session;
import nnu.mnr.satellite.service.resources.CaseDataService;
import nnu.mnr.satellite.utils.dt.RedisUtil;
import nnu.mnr.satellite.utils.security.JwtUtil;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.stereotype.Service;

import java.time.LocalDateTime;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.CopyOnWriteArraySet;

/**
 * WebSocket endpoint for local compute agent connections.
 * Each user can connect one local agent that executes
 * cloud-free mosaic computation tasks on the user's machine.
 */
@WsServerEndpoint(value = "/agent/{userId}")
@Service
@Slf4j
public class LocalAgentSocketService {

    @Autowired
    private RedisUtil redisUtil;

    @Autowired
    private CaseDataService caseDataService;

    // userId -> agent Session (one agent per user)
    private static final ConcurrentHashMap<String, Session> agentPool = new ConcurrentHashMap<>();

    // userId -> authenticated flag
    private static final ConcurrentHashMap<String, Boolean> authPool = new ConcurrentHashMap<>();

    // userId -> active nocloud taskIds (for disconnect cleanup)
    private static final ConcurrentHashMap<String, Set<String>> activeNoCloudTasks = new ConcurrentHashMap<>();

    private static final String AGENT_STATUS_PREFIX = "agent:status:";
    private static final long AGENT_STATUS_EXPIRATION = 60 * 60 * 24; // 24 hours

    @OnOpen
    public void onOpen(Session session, @PathParam(value = "userId") String userId) {
        Session existing = agentPool.get(userId);
        if (existing != null && existing.isOpen()) {
            existing.sendText(JSONObject.of("type", "replaced", "message", "Another agent connected").toJSONString());
            existing.close();
        }
        agentPool.put(userId, session);
        authPool.put(userId, false);
        log.info("Agent connected for user {}, awaiting authentication", userId);
    }

    @OnMessage
    public void onMessage(String message, Session session, @PathParam(value = "userId") String userId) {
        try {
            JSONObject msg = JSONObject.parseObject(message);
            String type = msg.getString("type");
            if (type == null) return;

            if (!"auth".equals(type) && !Boolean.TRUE.equals(authPool.get(userId))) {
                session.sendText(JSONObject.of("type", "error", "message", "Not authenticated").toJSONString());
                return;
            }

            switch (type) {
                case "auth" -> handleAuth(msg, session, userId);
                case "heartbeat" -> handleHeartbeat(session, userId);
                case "nocloud_status" -> handleNoCloudStatus(msg, userId);
                case "nocloud_complete" -> handleNoCloudComplete(msg, userId);
                case "nocloud_error" -> handleNoCloudError(msg, userId);
                default -> log.warn("Unknown message type from agent {}: {}", userId, type);
            }
        } catch (Exception e) {
            log.error("Error processing agent message from user {}: {}", userId, e.getMessage());
        }
    }

    @OnClose
    public void onClose(Session session, @PathParam(value = "userId") String userId) {
        agentPool.remove(userId);
        authPool.remove(userId);
        setAgentOffline(userId);

        // Mark interrupted nocloud tasks as error
        Set<String> activeTaskIds = activeNoCloudTasks.remove(userId);
        if (activeTaskIds != null) {
            for (String taskId : activeTaskIds) {
                try {
                    redisUtil.updateJsonField(taskId, "status", "ERROR");
                    redisUtil.updateJsonField(taskId, "error", "Agent disconnected");
                    caseDataService.updateCaseStatusById(taskId, "ERROR");
                } catch (Exception e) {
                    log.error("Failed to mark nocloud task {} as ERROR: {}", taskId, e.getMessage());
                }
            }
        }

        log.info("Agent disconnected for user {}", userId);
    }

    @OnError
    public void onError(Throwable throwable, @PathParam(value = "userId") String userId) {
        log.error("Agent WebSocket error for user {}: {}", userId, throwable.getMessage());
    }

    // --- Message handlers ---

    private void handleAuth(JSONObject msg, Session session, String userId) {
        String token = msg.getString("token");
        if (token == null || token.isEmpty()) {
            session.sendText(JSONObject.of("type", "auth_failed", "message", "Token required").toJSONString());
            session.close();
            return;
        }
        try {
            if (JwtUtil.isTokenExpired(token)) {
                session.sendText(JSONObject.of("type", "auth_failed", "message", "Token expired").toJSONString());
                session.close();
                return;
            }
            String tokenUserId = JwtUtil.getUserIdFromToken(token);
            if (!userId.equals(tokenUserId)) {
                session.sendText(JSONObject.of("type", "auth_failed", "message", "Token userId mismatch").toJSONString());
                session.close();
                return;
            }
        } catch (Exception e) {
            session.sendText(JSONObject.of("type", "auth_failed", "message", "Invalid token").toJSONString());
            session.close();
            return;
        }

        authPool.put(userId, true);
        setAgentOnline(userId);
        session.sendText(JSONObject.of("type", "registered", "userId", userId).toJSONString());
        log.info("Agent authenticated for user {}", userId);
    }

    private void handleHeartbeat(Session session, String userId) {
        updateAgentLastSeen(userId);
        session.sendText(JSONObject.of("type", "heartbeat_ack").toJSONString());
    }

    private void handleNoCloudStatus(JSONObject msg, String userId) {
        String taskId = msg.getString("taskId");
        if (taskId == null) return;
        String status = msg.getString("status");
        if (status != null) {
            redisUtil.updateJsonField(taskId, "status", status);
        }
        Double progress = msg.getDouble("progress");
        if (progress != null) {
            redisUtil.updateJsonField(taskId, "progress", progress);
        }
    }

    private void handleNoCloudComplete(JSONObject msg, String userId) {
        String taskId = msg.getString("taskId");
        if (taskId == null) return;

        Set<String> tasks = activeNoCloudTasks.get(userId);
        if (tasks != null) {
            tasks.remove(taskId);
        }

        redisUtil.updateJsonField(taskId, "status", "COMPLETE");
        redisUtil.updateJsonField(taskId, "end", LocalDateTime.now().toString());

        JSONObject result = msg.getJSONObject("result");
        if (result != null) {
            caseDataService.updateCaseResultById(taskId, result);
        }
        caseDataService.updateCaseStatusById(taskId, "COMPLETE");

        log.info("NoCloud task {} completed via local agent for user {}", taskId, userId);
    }

    private void handleNoCloudError(JSONObject msg, String userId) {
        String taskId = msg.getString("taskId");
        if (taskId == null) return;

        Set<String> tasks = activeNoCloudTasks.get(userId);
        if (tasks != null) {
            tasks.remove(taskId);
        }

        redisUtil.updateJsonField(taskId, "status", "ERROR");
        redisUtil.updateJsonField(taskId, "error", msg.getString("error"));
        caseDataService.updateCaseStatusById(taskId, "ERROR");

        log.info("NoCloud task {} failed via local agent for user {}: {}", taskId, userId, msg.getString("error"));
    }

    // --- Public API ---

    public boolean sendToAgent(String userId, String messageJson) {
        Session session = agentPool.get(userId);
        if (session != null && session.isOpen() && Boolean.TRUE.equals(authPool.get(userId))) {
            session.sendText(messageJson);
            return true;
        }
        return false;
    }

    public boolean isAgentOnline(String userId) {
        Session session = agentPool.get(userId);
        return session != null && session.isOpen() && Boolean.TRUE.equals(authPool.get(userId));
    }

    public void trackNoCloudTask(String userId, String taskId) {
        activeNoCloudTasks.computeIfAbsent(userId, k -> new CopyOnWriteArraySet<>()).add(taskId);
    }

    // --- Redis agent status ---

    private void setAgentOnline(String userId) {
        JSONObject status = JSONObject.of("online", true, "lastSeen", LocalDateTime.now().toString());
        redisUtil.addJsonDataWithExpiration(AGENT_STATUS_PREFIX + userId, status, AGENT_STATUS_EXPIRATION);
    }

    private void setAgentOffline(String userId) {
        JSONObject status = JSONObject.of("online", false, "lastSeen", LocalDateTime.now().toString());
        redisUtil.addJsonDataWithExpiration(AGENT_STATUS_PREFIX + userId, status, AGENT_STATUS_EXPIRATION);
    }

    private void updateAgentLastSeen(String userId) {
        redisUtil.updateJsonField(AGENT_STATUS_PREFIX + userId, "lastSeen", LocalDateTime.now().toString());
    }

    public JSONObject getAgentStatus(String userId) {
        JSONObject status = redisUtil.getJsonData(AGENT_STATUS_PREFIX + userId);
        if (status == null) {
            return JSONObject.of("online", false);
        }
        boolean actuallyOnline = isAgentOnline(userId);
        status.put("online", actuallyOnline);
        return status;
    }
}
