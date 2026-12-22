# Acetylation gene-level processing. The calculation follows the corrected
# research script, while input validation and output types are explicit.

acetyl_samples <- c("SCRaV_1", "SCRaV_2", "SCRaV_3",
                    "Con_1", "Con_2", "Con_3")

acetyl_headers <- c("Protein accession", "Position", "Amino acid",
                    "Protein description", "Gene name", "Modified sequence",
                    paste("Intensity", acetyl_samples))
protein_headers <- c("Protein accession", "Protein description", "Gene name",
                     "Unique peptides", paste("LFQ intensity", acetyl_samples),
                     paste("Normalized", acetyl_samples),
                     "FC (SCRaV/Con)", "P-value")

acetyl_numeric_cell <- function(cell, column, row, allow_missing = FALSE) {
  if (length(cell) != 1L) stop("Invalid cell in ", column, " at Excel row ", row)
  if (is.na(cell)) {
    if (allow_missing) return(0)
    stop("Missing intensity in ", column, " at Excel row ", row)
  }
  if (is.numeric(cell) && !inherits(cell, c("Date", "POSIXt"))) {
    value <- as.numeric(cell)
  } else if (is.character(cell)) {
    text <- trimws(cell)
    if (allow_missing && (!nzchar(text) || toupper(text) %in% c("NA", "N/A"))) {
      return(0)
    }
    value <- suppressWarnings(as.numeric(text))
    if (is.na(value)) stop("Nonnumeric intensity in ", column,
                           " at Excel row ", row)
  } else {
    stop("Nonnumeric intensity in ", column, " at Excel row ", row)
  }
  if (!is.finite(value) || value < 0) {
    stop("Intensity must be finite and nonnegative in ", column,
         " at Excel row ", row)
  }
  value
}

acetyl_numeric_matrix <- function(df, columns, excel_first_row,
                                  allow_missing = FALSE) {
  out <- matrix(0, nrow(df), length(columns))
  colnames(out) <- columns
  for (j in seq_along(columns)) {
    cells <- df[[columns[[j]]]]
    out[, j] <- vapply(seq_along(cells), function(i) {
      acetyl_numeric_cell(cells[[i]], columns[[j]],
                          excel_first_row + i - 1L, allow_missing)
    }, numeric(1))
  }
  out
}

acetyl_is_total_row <- function(df) {
  n <- nrow(df)
  if (n < 2L) return(FALSE)
  last_meta <- unlist(df[n, 1:6, drop = FALSE], use.names = FALSE)
  if (!all(is.na(last_meta) | trimws(as.character(last_meta)) == "")) {
    return(FALSE)
  }
  cells <- lapply(df[n, 7:12, drop = FALSE], `[[`, 1L)
  formula <- vapply(seq_along(cells), function(j) {
    x <- cells[[j]]
    if (!is.character(x)) return(FALSE)
    letter <- LETTERS[[j + 6L]]
    expected <- sprintf("^=?SUM\\(\\$?%s\\$?3:\\$?%s\\$?%d\\)$",
                        letter, letter, n + 1L)
    grepl(expected, trimws(x), ignore.case = TRUE)
  }, logical(1))
  if (all(formula)) return(TRUE)
  totals <- vapply(cells, function(x) {
    if (is.numeric(x)) return(as.numeric(x))
    if (is.character(x)) return(suppressWarnings(as.numeric(trimws(x))))
    NA_real_
  }, numeric(1))
  if (any(!is.finite(totals))) return(FALSE)
  prior <- acetyl_numeric_matrix(df[-n, , drop = FALSE],
                                 acetyl_headers[7:12], 3L)
  isTRUE(all.equal(unname(totals), unname(colSums(prior)),
                   tolerance = 1e-8))
}

read_acetyl_input <- function(path) {
  if (!file.exists(path) || !grepl("\\.xlsx$", path, ignore.case = TRUE)) {
    stop("ACE input must be an existing .xlsx file: ", path)
  }
  header <- names(readxl::read_excel(path, sheet = 1, skip = 1,
                                     n_max = 0, .name_repair = "minimal"))
  has_geneid <- "NCBI GeneID" %in% header
  if (!identical(header, c(acetyl_headers, if (has_geneid) "NCBI GeneID"))) {
    stop("ACE headers/order differ from the expected 12-column SCRaV/Con layout")
  }
  df <- as.data.frame(readxl::read_excel(
    path, sheet = 1, skip = 1,
    col_types = c(rep("text", 6L), rep("list", 6L), if (has_geneid) "text"),
    .name_repair = "minimal"), check.names = FALSE)
  if (!nrow(df)) stop("ACE input has no site rows")
  if (acetyl_is_total_row(df)) df <- df[-nrow(df), , drop = FALSE]
  if (!nrow(df)) stop("ACE input has no site rows after removing total")
  gene <- trimws(df[["Gene name"]])
  bad_gene <- which(is.na(gene) | !nzchar(gene))
  if (length(bad_gene)) {
    stop("Missing ACE Gene name at Excel row ", bad_gene[[1L]] + 2L,
         "; rows cannot be merged under an Unknown label")
  }
  accession <- trimws(df[["Protein accession"]])
  bad_acc <- which(is.na(accession) | !nzchar(accession))
  if (length(bad_acc)) {
    stop("Missing ACE Protein accession at Excel row ", bad_acc[[1L]] + 2L)
  }
  df[["Gene name"]] <- gene
  df[["Protein accession"]] <- accession
  list(data = df,
       intensity = acetyl_numeric_matrix(df, acetyl_headers[7:12], 3L))
}

read_correction_protein <- function(path) {
  if (!file.exists(path) || !grepl("\\.xlsx$", path, ignore.case = TRUE)) {
    stop("Protein input must be an existing pro_centered.xlsx file: ", path)
  }
  sheets <- readxl::excel_sheets(path)
  if (!"Normalized_FC_Pval" %in% sheets) {
    stop("Protein workbook needs a Normalized_FC_Pval sheet")
  }
  header <- names(readxl::read_excel(path, sheet = "Normalized_FC_Pval",
                                     n_max = 0, .name_repair = "minimal"))
  if (!identical(header[header != "NCBI GeneID"], protein_headers) || anyDuplicated(header)) {
    stop("Protein headers/order differ from the expected pro_centered.xlsx SCRaV/Con layout")
  }
  df <- as.data.frame(readxl::read_excel(
    path, sheet = "Normalized_FC_Pval",
    col_types = vapply(header, function(x) {
      if (x %in% c(protein_headers[1:4], "NCBI GeneID")) "text"
      else if (x %in% protein_headers[5:16]) "list" else "skip"
    }, character(1)),
    .name_repair = "minimal"), check.names = FALSE)
  if (!nrow(df)) stop("Protein input has no rows")
  accession <- trimws(df[["Protein accession"]])
  bad_acc <- which(is.na(accession) | !nzchar(accession))
  if (length(bad_acc)) {
    stop("Missing protein accession at Excel row ", bad_acc[[1L]] + 1L)
  }
  df[["Protein accession"]] <- accession
  raw <- acetyl_numeric_matrix(df, protein_headers[5:10], 2L,
                               allow_missing = TRUE)
  normalized <- acetyl_numeric_matrix(df, protein_headers[11:16], 2L,
                                      allow_missing = TRUE)
  list(data = df, raw = raw, normalized = normalized)
}

acetyl_center_row <- function(values) {
  nonzero <- values[values != 0]
  if (!length(nonzero)) return(rep(0, length(values)))
  ifelse(values != 0, values / mean(nonzero), 0)
}

acetyl_fc <- function(values) {
  case <- values[1:3]
  control <- values[4:6]
  case <- case[!is.na(case) & case != 0]
  control <- control[!is.na(control) & control != 0]
  if (!length(control)) return(NA_real_)
  if (!length(case)) return(0)
  mean(case) / mean(control)
}

acetyl_pvalue <- function(values) {
  case <- values[1:3]
  control <- values[4:6]
  case <- case[!is.na(case) & case > 0]
  control <- control[!is.na(control) & control > 0]
  if (length(case) < 2L || length(control) < 2L) return(NA_real_)
  tryCatch(stats::t.test(log2(case), log2(control),
                         var.equal = TRUE)$p.value,
           error = function(e) NA_real_)
}

acetyl_data_frame <- function(ace, protein) {
  site <- ace$data
  genes <- site[["Gene name"]]
  unique_genes <- unique(genes)
  site_group <- match(genes, unique_genes)
  first_site <- match(unique_genes, genes)
  n <- length(unique_genes)
  sums <- matrix(0, n, 6L)
  counts <- tabulate(site_group, nbins = n)
  for (i in seq_along(site_group)) {
    j <- site_group[[i]]
    sums[j, ] <- sums[j, ] + ace$intensity[i, ]
  }
  ace_normalized <- matrix(0, n, 6L)
  for (i in seq_len(n)) {
    ace_normalized[i, ] <- round(acetyl_center_row(sums[i, ]), 6L)
  }

  pro_gene <- protein$data[["Gene name"]]
  pro_valid <- !is.na(pro_gene) & nzchar(trimws(pro_gene))
  pro_gene <- trimws(pro_gene)
  pro_unique <- unique(pro_gene[pro_valid])
  pro_group <- match(pro_gene, pro_unique)
  best_row <- rep(NA_integer_, length(pro_unique))
  best_total <- rep(-Inf, length(pro_unique))
  total <- rowSums(protein$raw)
  for (i in which(pro_valid)) {
    j <- pro_group[[i]]
    # Strict > keeps the first row in a tie, as in the corrected script.
    if (total[[i]] > best_total[[j]]) {
      best_row[[j]] <- i
      best_total[[j]] <- total[[i]]
    }
  }
  matched <- match(unique_genes, pro_unique)
  pro_normalized <- matrix(NA_real_, n, 6L)
  corrected <- matrix(NA_real_, n, 6L)
  correction_accession <- rep(NA_character_, n)
  for (i in seq_len(n)) {
    j <- matched[[i]]
    if (is.na(j)) next
    chosen <- best_row[[j]]
    pro_normalized[i, ] <- protein$normalized[chosen, ]
    correction_accession[[i]] <- protein$data[["Protein accession"]][[chosen]]
    valid <- ace_normalized[i, ] != 0 & pro_normalized[i, ] != 0
    corrected[i, valid] <- round(ace_normalized[i, valid] /
                                   pro_normalized[i, valid], 6L)
  }
  fc <- vapply(seq_len(n), function(i) acetyl_fc(corrected[i, ]), numeric(1))
  pvalue <- vapply(seq_len(n), function(i) acetyl_pvalue(corrected[i, ]),
                   numeric(1))
  fc <- round(fc, 6L)

  full <- data.frame(
    `ACE protein accession` = site[["Protein accession"]][first_site],
    `Gene name` = unique_genes,
    `Protein description` = site[["Protein description"]][first_site],
    `Peptide count` = counts,
    check.names = FALSE, stringsAsFactors = FALSE)
  for (j in seq_along(acetyl_samples)) {
    full[[paste0(acetyl_samples[[j]], "_sum")]] <- sums[, j]
  }
  for (j in seq_along(acetyl_samples)) {
    full[[paste0("Normalized_ACE_", acetyl_samples[[j]])]] <- ace_normalized[, j]
  }
  for (j in seq_along(acetyl_samples)) {
    full[[paste0("Normalized_PRO_", acetyl_samples[[j]])]] <- pro_normalized[, j]
  }
  for (j in seq_along(acetyl_samples)) {
    full[[paste0("Corrected_", acetyl_samples[[j]])]] <- corrected[, j]
  }
  full[["FC (Corrected)"]] <- fc
  full[["P-value (Corrected)"]] <- pvalue
  full[["Correction protein accession"]] <- correction_accession
  if ("NCBI GeneID" %in% names(site)) {
    # Only acetylation source rows participate; correction protein IDs never do.
    ids_by_group <- split(site[["NCBI GeneID"]], factor(site_group, levels = seq_len(n)))
    full[["NCBI GeneID"]] <- vapply(ids_by_group, function(values) {
      ids <- unique(trimws(values))
      if (length(ids) == 1L && !is.na(ids) && grepl("^[1-9][0-9]*$", ids)) ids
      else NA_character_
    }, character(1), USE.NAMES = FALSE)
  }

  case_n <- rowSums(!is.na(corrected[, 1:3, drop = FALSE]) &
                      corrected[, 1:3, drop = FALSE] != 0)
  control_n <- rowSums(!is.na(corrected[, 4:6, drop = FALSE]) &
                         corrected[, 4:6, drop = FALSE] != 0)
  keep <- case_n >= 2L & control_n >= 2L
  up <- keep & !is.na(fc) & !is.na(pvalue) & fc >= 1.5 & pvalue < 0.05
  down <- keep & !is.na(fc) & !is.na(pvalue) &
    fc > 0 & fc <= 0.667 & pvalue < 0.05
  if (any(up & down)) stop("Invalid overlapping differential groups")
  list(full = full, filtered = full[keep, , drop = FALSE],
       up = full[up, , drop = FALSE], down = full[down, , drop = FALSE],
       n_sites = nrow(site), n_genes = n,
       matched = sum(!is.na(matched)), kept = sum(keep),
       up_count = sum(up), down_count = sum(down),
       case_n = case_n, control_n = control_n,
       fc = fc, pvalue = pvalue, keep = keep)
}

acetyl_summary_sheet <- function(title, labels, values) {
  data.frame(`项目` = c(title, labels), `数值` = c(NA_real_, as.numeric(values)),
             check.names = FALSE, stringsAsFactors = FALSE)
}

acetyl_workbook_sheets <- function(result) {
  n <- result$n_genes
  keep <- result$keep
  fc <- result$fc[keep]
  pv <- result$pvalue[keep]
  case_n <- result$case_n[keep]
  control_n <- result$control_n[keep]
  up_fc <- result$up[["FC (Corrected)"]]
  down_fc <- result$down[["FC (Corrected)"]]
  list(
    Filter_Summary = acetyl_summary_sheet(
      "乙酰化组矫正数据分析报告",
      c("总基因数", "筛选保留", "筛选删除", "FC 可计算", "FC 不可计算",
        "P-value 可计算", "P-value 不可计算", "P < 0.05",
        "上调", "下调"),
      c(n, result$kept, n - result$kept, sum(!is.na(fc)), sum(is.na(fc)),
        sum(!is.na(pv)), sum(is.na(pv)), sum(pv < 0.05, na.rm = TRUE),
        result$up_count, result$down_count)),
    Merged_Data = result$full,
    All_Summary = acetyl_summary_sheet(
      "乙酰化组筛选数据统计报告",
      c("筛选后基因数", "感染组 3 个非零", "感染组 2 个非零",
        "对照组 3 个非零", "对照组 2 个非零", "FC 可计算",
        "FC 不可计算", "P-value 可计算", "P-value 不可计算"),
      c(result$kept, sum(case_n == 3), sum(case_n == 2),
        sum(control_n == 3), sum(control_n == 2),
        sum(!is.na(fc)), sum(is.na(fc)), sum(!is.na(pv)), sum(is.na(pv)))),
    All_Filtered = result$filtered,
    Up_Summary = acetyl_summary_sheet(
      "上调基因统计报告 (FC>=1.5 & P<0.05)",
      c("上调基因数", "1.5 <= FC < 2", "2 <= FC < 3", "FC >= 3"),
      c(result$up_count, sum(up_fc >= 1.5 & up_fc < 2),
        sum(up_fc >= 2 & up_fc < 3), sum(up_fc >= 3))),
    `Up (FC>=1.5 & P<0.05)` = result$up,
    Down_Summary = acetyl_summary_sheet(
      "下调基因统计报告 (0<FC<=0.667 & P<0.05)",
      c("下调基因数", "0 < FC <= 0.2", "0.2 < FC <= 0.4",
        "0.4 < FC <= 0.667"),
      c(result$down_count, sum(down_fc > 0 & down_fc <= 0.2),
        sum(down_fc > 0.2 & down_fc <= 0.4),
        sum(down_fc > 0.4 & down_fc <= 0.667))),
    `Down (FC<=0.667 & P<0.05)` = result$down)
}
