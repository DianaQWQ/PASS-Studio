protein_report_metrics <- function(result) {
  case_count <- nrow(result$case_specific)
  control_count <- nrow(result$control_specific)
  rbind(result$summary, data.frame(
    metric = c("case_specific_rows", "control_specific_rows",
               "final_up_rows", "final_down_rows"),
    value = c(case_count, control_count, nrow(result$up) + case_count,
              nrow(result$down) + control_count)
  ))
}

protein_specific_sheet <- function(data) {
  labels <- names(data)
  widths <- pmax(16L, pmin(255L, nchar(labels, type = "width") + 4L))
  widths[labels == "Protein accession"] <- 26
  widths[labels == "Protein description"] <- 48
  columns <- lapply(seq_along(labels), function(i) {
    writexl::xl_col_spec(i, width = widths[[i]],
                        na = if (labels[[i]] == "NCBI GeneID") "" else NA_character_)
  })
  writexl::xl_sheet(data, cols = columns, freeze = "C2",
                    autofilter = nrow(data) > 0L, gridlines = FALSE)
}

protein_overview_sheet <- function(result, design, analysis, metrics) {
  counts <- stats::setNames(metrics$value, metrics$metric)
  specific <- unname(counts[c("case_specific_rows", "control_specific_rows")])
  two <- unname(result$specific_two)
  across <- function(values) c(as.list(values), list(sum(values)))
  not_computable <- sum(is.na(result$all[[result$fc_column]]) | is.na(result$all[["P-value"]]))
  not_significant <- counts[["kept_rows"]] - nrow(result$up) - nrow(result$down) - not_computable

  rows <- list(
    `6` = list("比较口径", "条目数", "上调", "下调", "未达阈值", "无法计算"),
    `7` = list("常规差异比较", counts[["kept_rows"]], counts[["up_rows"]],
               counts[["down_rows"]], not_significant, not_computable),
    `8` = list("组特异检出", sum(specific), specific[[1L]], specific[[2L]]),
    `9` = list("最终合计（含组特异）", NA, counts[["final_up_rows"]], counts[["final_down_rows"]]),
    `14` = list("统计项目", "实验组", "对照组", "合计"),
    `15` = c(list("组特异检出"), across(specific)),
    `16` = c(list("本组恰有 2 次检出"), across(two)),
    `17` = c(list("本组至少 3 次检出"), across(specific - two)),
    `21` = list("统计项目", "数量"),
    `22` = list("预处理总条目", counts[["input_rows"]]),
    `23` = list("未进入常规比较", counts[["removed_rows"]]),
    `24` = list("所有样本均未检出", counts[["all_zero_rows"]]),
    `25` = list("部分样本未检出", counts[["partial_zero_rows"]]),
    `26` = list("所有样本均检出", counts[["no_zero_rows"]]),
    `27` = list("原始强度缺失（单元格）", counts[["missing_intensity_cells"]]),
    `31` = list("样本序号")
  )
  case_samples <- design$column[design$group == analysis$case_group]
  control_samples <- design$column[design$group == analysis$control_group]
  sample_count <- max(length(case_samples), length(control_samples))
  last_row <- 31L + sample_count
  data_rows <- seq.int(2L, last_row)
  widths <- stats::setNames(c(2, 34, 14, 14, 14, 14, 16, 2), LETTERS[1:8])
  body <- writexl::xl_font(name = "Microsoft YaHei", size = 10, color = "#233B50") +
    writexl::xl_align(vertical = "center")
  header <- body + writexl::xl_font(bold = TRUE) + writexl::xl_fill(background = "#F0F3F5")
  band <- body + writexl::xl_font(bold = TRUE) + writexl::xl_fill(background = "#E6EFF5")
  stripe <- body + writexl::xl_fill(background = "#F7FAFC")
  note <- body + writexl::xl_font(color = "#4E6374") + writexl::xl_align(wrap = TRUE)
  title <- body + writexl::xl_font(size = 14, bold = TRUE) +
    writexl::xl_border(bottom = "thin", bottom_color = "#D4E1E9")

  merges <- list()
  heights <- stats::setNames(rep(17, length(data_rows)), data_rows)
  heights[c("4", "12", "19", "28", "29")] <- 8
  merge <- function(row, value, format, first = "B", last = "G", height = 17) {
    range <- sprintf("%s%d:%s%d", first, row, last, row)
    merges[[length(merges) + 1L]] <<- writexl::xl_merge(range, value, format)
    span <- sum(widths[seq.int(match(first, names(widths)), match(last, names(widths)))])
    lines <- ceiling(nchar(value, type = "width") / (span - 5))
    key <- as.character(row)
    heights[[key]] <<- max(heights[[key]], height, lines * 15 + 2)
  }
  merge(2L, "蛋白组统计总览", title, height = 26)
  merge(3L, sprintf("实验组 %s，对照组 %s。计数单位为蛋白条目。",
                    analysis$case_group, analysis$control_group), note)
  merge(5L, "差异与最终合计", band, height = 22)
  merge(10L, "实验组特异计入上调，对照组特异计入下调。组特异按原始 LFQ 检出判定。", note)
  merge(11L, sprintf("常规比较每组至少 %d 个正值。上调 FC ≥ %s，下调 0 < FC ≤ %s，均要求 P < %s。",
                     analysis$min_nonzero_per_group, analysis$up_fc,
                     analysis$down_fc, analysis$p_threshold), note)
  merge(13L, "组特异检出", band, height = 22)
  merge(18L, "本组至少 2 个正 LFQ 值，另一组 0 个。原始强度为空或为零时按未检出计。", note)
  merge(20L, "筛选与质控", band, height = 22)
  merge(30L, "样本对应", band, height = 22)
  merge(31L, "实验组", header, "C", "D")
  merge(31L, "对照组", header, "E", "G")
  for (i in seq_len(sample_count)) {
    row <- i + 31L
    rows[[as.character(row)]] <- list(paste("样本", i))
    sample_format <- if (i %% 2L == 1L) stripe else body
    sample_format <- sample_format + writexl::xl_align(wrap = TRUE)
    if (i <= length(case_samples)) merge(row, case_samples[[i]], sample_format, "C", "D")
    if (i <= length(control_samples)) merge(row, control_samples[[i]], sample_format, "E", "G")
  }

  report <- as.data.frame(matrix("", nrow = length(data_rows), ncol = length(widths)))
  for (column in 2:7) {
    values <- lapply(data_rows, function(row) {
      line <- rows[[as.character(row)]]
      if (length(line) < column - 1L) NA else line[[column - 1L]]
    })
    formats <- lapply(data_rows, function(row) {
      if (row %in% c(6L, 14L, 21L, 31L)) {
        return(if (column == 2L) header else header + writexl::xl_align(horizontal = "center"))
      }
      format <- if (row == 9L) band else if (row %in% c(7L, 15L, 17L, 22L, 24L, 26L)) stripe else body
      if (column > 2L) format <- format + writexl::xl_num_format("#,##0")
      if (row %in% 7:9 && column %in% 4:5) {
        format <- format + writexl::xl_font(color = c("#A04448", "#336B87")[[column - 3L]])
      }
      format
    })
    report[[column]] <- writexl::xl_cell_general(value = values, format = formats, na = "")
  }
  names(report) <- rep("", ncol(report))
  writexl::xl_sheet(
    report, gridlines = FALSE, tab_color = "#336B87",
    cols = lapply(seq_along(widths), function(i) writexl::xl_col_spec(i, width = widths[[i]], na = "")),
    rows = lapply(data_rows, function(row) writexl::xl_row_spec(row - 1L, height = heights[[as.character(row)]])),
    merge = merges, view = writexl::xl_sheet_view(active = TRUE, selection = "B2"),
    page = writexl::xl_page_setup(orientation = "landscape", fit_to = c(1L, 0L),
                                 print_area = sprintf("B2:G%d", last_row))
  )
}

protein_differential_sheets <- function(result, design, analysis, metrics) {
  c(
    list(`蛋白组统计总览` = protein_overview_sheet(result, design, analysis, metrics)),
    protein_workbook_sheets(list(All = result$all, Up = result$up, Down = result$down)),
    list(`实验组特异检出` = protein_specific_sheet(result$case_specific),
         `对照组特异检出` = protein_specific_sheet(result$control_specific),
         Summary = writexl::xl_sheet(result$summary, view = writexl::xl_sheet_view(visible = FALSE)))
  )
}
