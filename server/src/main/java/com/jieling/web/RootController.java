package com.jieling.web;

import com.jieling.config.DistLocator;
import org.springframework.core.io.FileSystemResource;
import org.springframework.core.io.Resource;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

import java.nio.file.Files;

/**
 * 根路径直接给 index.html。
 *
 * <p>为什么不靠资源处理器：Spring 的 welcome-page 机制会先接管 "/"，
 * 而它只认默认静态位置（classpath:/static/ 等），不认我们自定义的 file 位置。
 * 结果就是 "/" 返回 404，而 "/some/route" 反而正常 —— 排查起来很反直觉。
 */
@RestController
public class RootController {

    private final DistLocator dist;

    public RootController(DistLocator dist) {
        this.dist = dist;
    }

    @GetMapping(value = {"/", "/index.html"}, produces = MediaType.TEXT_HTML_VALUE)
    public ResponseEntity<Resource> index() {
        if (!dist.available() || !Files.exists(dist.index())) {
            return ResponseEntity.status(503).build();
        }
        return ResponseEntity.ok()
                .contentType(MediaType.TEXT_HTML)
                .body(new FileSystemResource(dist.index()));
    }
}
