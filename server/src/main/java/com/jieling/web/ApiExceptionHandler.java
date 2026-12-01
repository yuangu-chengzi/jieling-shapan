package com.jieling.web;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.dao.OptimisticLockingFailureException;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.MethodArgumentNotValidException;
import org.springframework.web.servlet.resource.NoResourceFoundException;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;

import java.util.LinkedHashMap;
import java.util.Map;

/**
 * 把所有错误转成契约里的形状：{"error": {"code": ..., "message": ...}}
 *
 * <p>⚠️ 不要写 catch-all 的 Exception 处理把框架已经处理好的行为盖掉
 * （上个项目踩过：ResponseStatusException 被吞成 500）。
 * 这里只处理明确列出的几类。
 */
@RestControllerAdvice
public class ApiExceptionHandler {

    private static final Logger log = LoggerFactory.getLogger(ApiExceptionHandler.class);

    private ResponseEntity<Map<String, Object>> body(HttpStatus status, String code, String message) {
        Map<String, Object> err = new LinkedHashMap<>();
        err.put("code", code);
        err.put("message", message);
        return ResponseEntity.status(status).body(Map.of("error", err));
    }

    @ExceptionHandler(NotFound.class)
    public ResponseEntity<Map<String, Object>> notFound(NotFound e) {
        return body(HttpStatus.NOT_FOUND, "not_found", e.getMessage());
    }

    /** 同步写复核失败：这一轮读到的对话已经变了，结果不能硬写。 */
    @ExceptionHandler(Conflict.class)
    public ResponseEntity<Map<String, Object>> conflict(Conflict e) {
        return body(HttpStatus.CONFLICT, "conflict", e.getMessage());
    }

    /** 乐观锁冲突：同一行的另一个写入先提交了，让前端刷新再试。 */
    @ExceptionHandler(OptimisticLockingFailureException.class)
    public ResponseEntity<Map<String, Object>> optimistic(OptimisticLockingFailureException e) {
        return body(HttpStatus.CONFLICT, "conflict",
                "这条记录刚被别的请求改过，请刷新再试");
    }

    @ExceptionHandler(IllegalArgumentException.class)
    public ResponseEntity<Map<String, Object>> badRequest(IllegalArgumentException e) {
        return body(HttpStatus.BAD_REQUEST, "bad_request", e.getMessage());
    }

    @ExceptionHandler(MethodArgumentNotValidException.class)
    public ResponseEntity<Map<String, Object>> invalid(MethodArgumentNotValidException e) {
        String msg = e.getBindingResult().getFieldErrors().stream()
                .findFirst()
                .map(f -> f.getField() + " " + f.getDefaultMessage())
                .orElse("请求参数不合法");
        return body(HttpStatus.BAD_REQUEST, "invalid_argument", msg);
    }

    /**
     * 静态资源找不到要给 404，不能被下面的 catch-all 吞成 500。
     * （真踩过：根路径 500，实际只是没回落 index.html）
     */
    @ExceptionHandler(NoResourceFoundException.class)
    public ResponseEntity<Map<String, Object>> noResource(NoResourceFoundException e) {
        return body(HttpStatus.NOT_FOUND, "not_found", e.getMessage());
    }

    @ExceptionHandler(Exception.class)
    public ResponseEntity<Map<String, Object>> other(Exception e) {
        // 兜底也要留日志 —— 静默吞掉会让真正的 bug 消失
        log.error("未处理的异常", e);
        return body(HttpStatus.INTERNAL_SERVER_ERROR, "internal",
                e.getClass().getSimpleName() + ": " + e.getMessage());
    }
}
