# Targeted checks for the corrected missing-value and input-validation rules.
if (.Platform$OS.type == "windows") {
  invisible(try(Sys.setlocale("LC_CTYPE", ""), silent = TRUE))
}
script_arg <- grep("^--file=", commandArgs(trailingOnly = FALSE), value = TRUE)
if (length(script_arg) != 1L) stop("Run this file with Rscript")
script_file <- normalizePath(sub("^--file=", "", script_arg), mustWork = TRUE)
project_dir <- normalizePath(file.path(dirname(script_file), ".."),
                             winslash = "/", mustWork = TRUE)
source(file.path(project_dir, "R", "acetylation.R"), encoding = "UTF-8")

values <- c(NA_real_, 2, 4, 1, 2, NA_real_)
stopifnot(identical(acetyl_fc(values), 2))
expected_p <- stats::t.test(log2(c(2, 4)), log2(c(1, 2)),
                            var.equal = TRUE)$p.value
stopifnot(isTRUE(all.equal(acetyl_pvalue(values), expected_p,
                           tolerance = 1e-14)))
stopifnot(is.na(acetyl_pvalue(c(NA_real_, 2, NA_real_, 1, 2, NA_real_))))

rejects <- function(expression) inherits(tryCatch(expression,
                                                  error = identity), "error")
stopifnot(rejects(acetyl_numeric_cell("bad", "Intensity SCRaV_1", 3L)))
stopifnot(rejects(acetyl_numeric_cell(NA_real_, "Intensity SCRaV_1", 3L)))
stopifnot(rejects(acetyl_numeric_cell(-1, "Intensity SCRaV_1", 3L)))
stopifnot(identical(acetyl_numeric_cell(NA_real_, "LFQ intensity SCRaV_1",
                                              2L, allow_missing = TRUE), 0))
cat("PASS: acetyl missing-value FC/P and invalid-input checks\n")

genes <- c("case-only", "control-sites", "control-sites", "one-other",
           "unpaired", "constant", "paired")
ace <- list(
  data = data.frame(`Gene name` = genes, `Protein accession` = paste0("XP_", genes),
                    `Position` = as.character(seq_along(genes)), `Amino acid` = "K",
                    `Protein description` = genes, check.names = FALSE),
  intensity = rbind(c(4, 8, 0, 0, 0, 0),
                    c(0, 0, 0, 4, 0, 0),
                    c(0, 0, 0, 0, 8, 0),
                    c(6, 7, 8, 1, 0, 0),
                    c(1, 2, 4, 8, 16, 32),
                    c(2, 2, 2, 4, 4, 4),
                    c(8, 16, 32, 1, 2, 4)))
protein <- list(
  data = data.frame(`Gene name` = c("unpaired", "paired"),
                    `Protein accession` = c("XP_1", "XP_2"), check.names = FALSE),
  raw = rbind(c(1, 1, 1, 1, 0, 0), rep(1, 6)))
protein$normalized <- protein$raw
result <- acetyl_data_frame(ace, protein)
extra <- acetyl_supplement(result, ace)
stopifnot(
  identical(extra$case[["Gene name"]], "case-only"),
  identical(extra$control[["Gene name"]], "control-sites"),
  identical(extra$case[["同位点证据"]], "同一位点重复检出"),
  identical(extra$control[["同位点证据"]], "同一位点重复不足"),
  identical(extra$case[["实验组 1 原始乙酰化"]], 4),
  identical(extra$case[["实验组 1 乙酰化归一化值"]], 0.666667),
  is.na(extra$case[["实验组 1 蛋白归一化值"]]),
  is.na(extra$case[["NCBI GeneID"]]),
  identical(extra$case[["蛋白定量与配对说明"]], "本组有效样本配对不足、对照组蛋白定量不足"),
  identical(extra$control[["蛋白定量与配对说明"]], "本组有效样本配对不足、实验组蛋白定量不足"),
  identical(extra$uncorrected[["Gene name"]], c("unpaired", "constant")),
  identical(extra$uncorrected[["未校正 FC"]], c(0.125, 0.5)),
  identical(extra$uncorrected[["原阈值判定"]], c("下调", "FC 或 P 值不可计算")),
  is.na(extra$uncorrected[["原始 P 值"]][2L]),
  identical(result$filtered[["Gene name"]], "paired"),
  extra$remaining == 1L)

mapped <- tempfile(fileext = ".csv")
writeLines(c("canonical,sample,group",
             paste(acetyl_samples, paste0("sample-", 1:6),
                   rep(c("treated", "baseline"), each = 3L), sep = ",")), mapped)
display <- acetyl_display_samples(mapped)
stopifnot(identical(display$group, c("treated", "baseline")),
          identical(display$sample, paste0("sample-", 1:6)))
book <- acetyl_workbook_sheets(result, extra, display)
stopifnot(length(book) == 8L,
          identical(names(book)[c(1, 6:8)],
                    c("乙酰化统计总览", "实验组特异检出", "对照组特异检出", "未校正补充比较")),
          identical(book[[1L]][["说明"]][1L], "实验组 treated，对照组 baseline"),
          "组特异检出" %in% book[[1L]][["类别"]])
cat("PASS: raw specificity, unpaired testing, unmapped IDs and portable sample names\n")
