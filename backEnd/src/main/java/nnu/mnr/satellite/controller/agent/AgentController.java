package nnu.mnr.satellite.controller.agent;

import com.alibaba.fastjson2.JSONObject;
import nnu.mnr.satellite.service.websocket.LocalAgentSocketService;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;

/**
 * REST controller for local compute agent management.
 * Provides agent status queries.
 */
@RestController
@RequestMapping("/api/v1/agent")
public class AgentController {

    @Autowired
    private LocalAgentSocketService localAgentSocketService;

    @GetMapping("/status/{userId}")
    public ResponseEntity<JSONObject> getAgentStatus(@PathVariable String userId) {
        JSONObject status = localAgentSocketService.getAgentStatus(userId);
        return ResponseEntity.ok(status);
    }
}
