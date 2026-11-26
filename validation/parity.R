# Compare actual browser downloads with a fresh deterministic PAM50 calculation.
suppressPackageStartupMessages(library(SummarizedExperiment))
RNGkind("Mersenne-Twister", "Inversion", "Rejection")
work <- commandArgs(TRUE)[1]
check_export <- function(filename, expected) {
    actual <- read.delim(filename, comment.char = "#", check.names = FALSE,
                         colClasses = "character")
    stopifnot(identical(names(actual), names(expected)), nrow(actual) == nrow(expected))
    for (field in names(expected)) {
        x <- expected[[field]]
        y <- actual[[field]]
        valid <- identical(is.na(x), is.na(y))
        if (is.numeric(x)) {
            valid <- valid && isTRUE(all.equal(as.numeric(y), as.numeric(x),
                                                tolerance = 1e-12, check.attributes = FALSE))
        } else {
            valid <- valid && identical(as.character(y), as.character(x))
        }
        if (!valid) stop("Mismatch in ", basename(filename), ", field ", field)
    }
    cat("PASS", basename(filename), nrow(actual), "rows", ncol(actual), "columns\n")
}
for (id in c("OSLO", "TCGA")) {
    raw <- id == "TCGA"
    prefix <- if (raw) "TCGABRCAsub" else "OSLO2EMIT0"
    read_table <- function(suffix, ...) {
        p <- system.file("RshinyTest", paste0(prefix, "_", suffix, ".txt"),
                         package = "BreastSubtypeR", mustWork = TRUE)
        read.delim(p, check.names = FALSE, ...)
    }
    expr <- as.matrix(read_table(if (raw) "GEX_RawCounts" else "GEX_log2.FPKM", row.names = 1))
    storage.mode(expr) <- "double"  # Both package parser paths produce a numeric matrix.
    ann <- read_table("anno")
    clinical <- read_table("clinical")
    rownames(ann) <- ann$probe
    rownames(clinical) <- clinical$PatientID
    stopifnot(identical(dim(expr), if (raw) c(5350L,100L) else c(569L,102L)),
              identical(rownames(ann), rownames(expr)), identical(rownames(clinical), colnames(expr)),
              ("Length" %in% names(ann)) == raw)
    se <- SummarizedExperiment(assays = list(counts = expr), rowData = S4Vectors::DataFrame(ann),
                               colData = S4Vectors::DataFrame(clinical))
    set.seed(1992026)
    mapped <- BreastSubtypeR::Mapping(se, RawCounts = raw, impute = FALSE, verbose = TRUE)
    nc <- mapped$se_NC
    clinical_ok <- all(c("TSIZE", "NODE") %in% names(colData(nc)))
    stopifnot(identical(clinical_ok, !raw))
    if (clinical_ok) colData(nc)$NODE <- as.numeric(colData(nc)$NODE)
    set.seed(20260831)
    fit <- BreastSubtypeR::BS_parker(nc, hasClinical = clinical_ok, Subtype = FALSE,
                                     calibration = "Internal", internal = "medianCtr")
    tab <- as.data.frame(fit$BS.all)
    calls <- data.frame(PatientID = tab$PatientID, Call_5class = tab$BS)
    tab$Call_5class <- tab$BS
    tab$BS <- NULL
    if ("BS.Subtype" %in% names(tab)) {
        tab$Call_4class <- tab$BS.Subtype
        tab$BS.Subtype <- NULL
    }
    scores <- as.data.frame(fit$score.ROR)
    if (nrow(scores)) {
        if (!"PatientID" %in% names(scores))
            scores$PatientID <- if ("sample" %in% names(scores)) scores$sample else rownames(scores)
        for (field in setdiff(names(scores), c(names(tab), "sample")))
            tab[[field]] <- scores[[field]][match(tab$PatientID, scores$PatientID)]
    }
    check_export(file.path(work, paste0(id, "-calls.tsv")), calls)
    check_export(file.path(work, paste0(id, "-full.tsv")), tab)
}
