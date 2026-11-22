package com.jieling.config;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.jieling.domain.CaseEntity;
import com.jieling.domain.PlanEntity;
import com.jieling.repo.CaseRepo;
import com.jieling.repo.PlanRepo;
import com.jieling.service.CaseService;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.core.io.ClassPathResource;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

import java.io.InputStream;
import java.util.List;

/**
 * 空库时灌三个预置案子，方便一打开就有东西可点。
 *
 * <p>只在库为空时做 —— 绝不会覆盖用户自己的数据。
 */
@Component
public class DataSeeder implements ApplicationRunner {

    private static final Logger log = LoggerFactory.getLogger(DataSeeder.class);

    public record SeedParty(String role, String name, String position,
                            String bottomLine, List<String> lifeSituation, String notes) {}

    public record SeedClause(String clauseId, String text) {}

    public record SeedCase(String caseId, String title, String summary,
                           List<SeedParty> parties, List<SeedClause> plan) {}

    public record SeedFile(List<SeedCase> cases) {}

    private final CaseRepo cases;
    private final PlanRepo plans;
    private final CaseService caseService;
    private final ObjectMapper mapper;

    public DataSeeder(CaseRepo cases, PlanRepo plans, CaseService caseService,
                      ObjectMapper mapper) {
        this.cases = cases;
        this.plans = plans;
        this.caseService = caseService;
        this.mapper = mapper;
    }

    @Override
    @Transactional
    public void run(ApplicationArguments args) throws Exception {
        if (cases.count() > 0) {
            return;
        }
        ClassPathResource res = new ClassPathResource("seed/cases.json");
        if (!res.exists()) {
            log.info("没有 seed/cases.json，跳过播种");
            return;
        }
        try (InputStream in = res.getInputStream()) {
            SeedFile file = mapper.readValue(in, SeedFile.class);
            for (SeedCase c : file.cases()) {
                cases.save(new CaseEntity(c.caseId(), c.title(), c.summary(),
                        caseService.writeParties(c.parties().stream()
                                .map(p -> new com.jieling.dto.Dtos.Party(
                                        p.role(), p.name(), p.position(), p.bottomLine(),
                                        p.lifeSituation(), p.notes()))
                                .toList())));
                // 备注留空（2026-11-22）：原来写「预置方案」，界面上就出现
                // 「v1 · 预置方案」，用户不知道这是什么。现在方案列表里只显示 v1。
                // 种子方案**不会被自动选中** —— 进案子看到的是空的，
                // 要用的话在「已经存过的版本」里点一下（演示视频要用这一份）。
                String clausesJson = caseService.writeJson(c.plan());
                plans.save(new PlanEntity("p_" + c.caseId(), c.caseId(), 1,
                        clausesJson, ""));
            }
            log.info("已播种 {} 个预置案子", file.cases().size());
        }
    }
}
