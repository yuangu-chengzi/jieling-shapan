package com.jieling.config;

import org.springframework.stereotype.Component;

import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;

/**
 * 定位前端打包目录。启动时算一次。
 *
 * <p>⚠️ 不能用 {@code file:../web/dist/} 这种相对路径 —— Spring 会按 classpath 相对解析，
 * 结果找不到文件。必须给绝对路径。
 */
@Component
public class DistLocator {

    private final Path dist;

    public DistLocator() {
        Path cwd = Paths.get("").toAbsolutePath();
        this.dist = cwd.resolveSibling("web").resolve("dist");
    }

    public boolean available() {
        return Files.isDirectory(dist);
    }

    public Path index() {
        return dist.resolve("index.html");
    }

    public String location() {
        return dist.toUri().toString();
    }

    public Path path() {
        return dist;
    }
}
