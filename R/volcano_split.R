# The split pipeline reuses the existing volcano renderer without changing
# the combined pipeline or adding plot settings to preprocessing.
prepare_volcano_input <- function(result) {
  data <- result$all
  gene <- as.character(data[["Gene name"]])
  absent <- is.na(gene) | !nzchar(trimws(gene))
  gene[absent] <- as.character(data[["Protein accession"]][absent])
  data.frame(
    input_excel_row = which(result$keep) + 1L,
    protein_accession = as.character(data[["Protein accession"]]),
    gene = gene,
    fc = as.numeric(data[[result$fc_column]]),
    p_value = as.numeric(data[["P-value"]]),
    stringsAsFactors = FALSE
  )
}

make_split_volcano <- function(input, analysis, preset) {
  rows <- input$input_excel_row - 1L
  if (!length(rows) || is.unsorted(rows, strictly = TRUE)) {
    stop("Volcano input rows must be strictly increasing")
  }
  all <- data.frame(
    "Protein accession" = input$protein_accession,
    "Gene name" = input$gene,
    "FC" = input$fc,
    "P-value" = input$p_value,
    check.names = FALSE, stringsAsFactors = FALSE
  )
  keep <- rep(FALSE, max(rows))
  keep[rows] <- TRUE
  make_protein_volcano(
    list(all = all, keep = keep, fc_column = "FC"),
    analysis, preset
  )
}
