-- ==============================================================
-- 1.  CREATE DATABASE (SAFELY)
-- ==============================================================

USE master;
GO

IF DB_ID('Quality_Compliance_DW') IS NULL
BEGIN
    CREATE DATABASE Quality_Compliance_DW;
END
GO

USE Quality_Compliance_DW;
GO

-- ==============================================================
-- 2.  CREATE SCHEMAS
-- ==============================================================

IF NOT EXISTS (SELECT 1 FROM sys.schemas WHERE name = 'dim')
    EXEC ('CREATE SCHEMA dim');
GO

IF NOT EXISTS (SELECT 1 FROM sys.schemas WHERE name = 'fact')
    EXEC ('CREATE SCHEMA fact');
GO

-- ==============================================================
-- 3.  DIMENSION TABLES
-- ==============================================================

-- dim.DimProducts
IF NOT EXISTS (SELECT 1 FROM sys.tables WHERE schema_id = SCHEMA_ID('dim') AND name = 'DimProducts')
BEGIN
    CREATE TABLE dim.DimProducts (
        ProductID INT NOT NULL PRIMARY KEY,
        ProductName NVARCHAR(200) NOT NULL,
        Category NVARCHAR(100) NOT NULL,
        OriginCountry NVARCHAR(100) NOT NULL,
        RatedWattage DECIMAL(10, 2) NOT NULL,
        EnergyClass NVARCHAR(10) NOT NULL -- e.g. A++, A+, A, B, C, D
    );
END
GO

-- dim.DimCity
IF NOT EXISTS (SELECT 1 FROM sys.tables WHERE schema_id = SCHEMA_ID('dim') AND name = 'DimCity')
BEGIN
    CREATE TABLE dim.DimCity (
        CityID INT IDENTITY (1, 1) NOT NULL PRIMARY KEY,
        CityName NVARCHAR (100) NOT NULL UNIQUE,
        Region NVARCHAR (100) NOT NULL
    );
END
GO

-- dim.DimDate
IF NOT EXISTS (SELECT 1 FROM sys.tables WHERE schema_id = SCHEMA_ID('dim') AND name = 'DimDate')
BEGIN
    CREATE TABLE dim.DimDate (
        DateID INT NOT NULL PRIMARY KEY, -- Format: YYYYMMDD
        FullDate DATE NOT NULL,
        Year INT NOT NULL,
        Quarter INT NOT NULL,
        Month INT NOT NULL,
        MonthName NVARCHAR (20) NOT NULL,
        IsWeekend BIT NOT NULL
    );
END
GO

-- ==============================================================
-- 4.  FACT TABLE & LOGS
-- ==============================================================

-- Leave legacy columns in place for the separate migration.
IF OBJECT_ID(N'fact.FactInspections', N'U') IS NULL
BEGIN
    CREATE TABLE fact.FactInspections
    (
        InspectionID      INT             NOT NULL  PRIMARY KEY,
        ProductID         INT             NOT NULL,
        DateID            INT             NOT NULL,
        MeasuredWattage   DECIMAL(10, 2)  NOT NULL,
        CityID            INT             NOT NULL,
        Result            NVARCHAR(10)    NOT NULL,     -- 'Pass' or 'Fail'

        CONSTRAINT FK_Inspections_Products FOREIGN KEY (ProductID) REFERENCES dim.DimProducts (ProductID),
        CONSTRAINT FK_Inspections_City FOREIGN KEY (CityID) REFERENCES dim.DimCity (CityID),
        CONSTRAINT FK_Inspections_Date FOREIGN KEY (DateID) REFERENCES dim.DimDate (DateID),
        CONSTRAINT CK_Inspections_Result CHECK (Result IN ('Pass', 'Fail'))
    );
END
GO

-- fact.Quarantine_Logs
IF NOT EXISTS (SELECT 1 FROM sys.tables WHERE schema_id = SCHEMA_ID('fact') AND name = 'Quarantine_Logs')
BEGIN
    CREATE TABLE fact.Quarantine_Logs (
        LogID INT IDENTITY (1, 1) NOT NULL PRIMARY KEY,
        RawData NVARCHAR (MAX) NULL,
        ErrorMessage NVARCHAR (500) NULL,
        SourceFile NVARCHAR (260) NULL,
        DetectionTimestamp DATETIME2 NOT NULL DEFAULT GETDATE ()
    );
END
GO

-- fact.Quarantine_Alerts
IF NOT EXISTS (SELECT 1 FROM sys.tables WHERE schema_id = SCHEMA_ID('fact') AND name = 'Quarantine_Alerts')
BEGIN
    CREATE TABLE fact.Quarantine_Alerts (
        AlertID INT IDENTITY (1, 1) NOT NULL PRIMARY KEY,
        AlertDate DATETIME2 NOT NULL DEFAULT GETDATE (),
        FailedRecords INT NOT NULL,
        TotalRecords INT NOT NULL,
        QuarantineRate DECIMAL(5, 2) NOT NULL, -- e.g. 5.43 for 5.43%
        AlertMessage NVARCHAR (500) NOT NULL
    );
END
GO

-- ==============================================================
-- 5.  OPTIONAL INDEXES
-- ==============================================================

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_FactInspections_ProductID' AND object_id = OBJECT_ID('fact.FactInspections'))
BEGIN
    CREATE NONCLUSTERED INDEX IX_FactInspections_ProductID ON fact.FactInspections (ProductID);
END
GO

-- Legacy installations get these indexes during migration.
IF COL_LENGTH('fact.FactInspections', 'DateID') IS NOT NULL
AND NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_FactInspections_DateID' AND object_id = OBJECT_ID('fact.FactInspections'))
BEGIN
    EXEC (N'CREATE NONCLUSTERED INDEX IX_FactInspections_DateID ON fact.FactInspections (DateID)');
END
GO

IF COL_LENGTH('fact.FactInspections', 'CityID') IS NOT NULL
AND NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_FactInspections_CityID' AND object_id = OBJECT_ID('fact.FactInspections'))
BEGIN
    EXEC (N'CREATE NONCLUSTERED INDEX IX_FactInspections_CityID ON fact.FactInspections (CityID)');
END
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_Quarantine_DetectionTimestamp' AND object_id = OBJECT_ID('fact.Quarantine_Logs'))
BEGIN
    CREATE NONCLUSTERED INDEX IX_Quarantine_DetectionTimestamp ON fact.Quarantine_Logs (DetectionTimestamp);
END
GO

-- Seed the sample dimensions even when the fact table is empty.
INSERT INTO dim.DimCity (CityName, Region)
SELECT c.CityName, c.Region
FROM (VALUES
    ('Riyadh', 'Central'), ('Buraidah', 'Central'),
    ('Jeddah', 'Western'), ('Mecca', 'Western'), ('Medina', 'Western'),
    ('Taif', 'Western'), ('Yanbu', 'Western'),
    ('Dammam', 'Eastern'), ('Khobar', 'Eastern'), ('Dhahran', 'Eastern'),
    ('Jubail', 'Eastern'), ('Abha', 'Southern'), ('Najran', 'Southern'),
    ('Tabuk', 'Northern'), ('Hail', 'Northern'), ('Other', 'Other')
) AS c(CityName, Region)
WHERE NOT EXISTS (
    SELECT 1 FROM dim.DimCity WITH (UPDLOCK, HOLDLOCK) WHERE CityName = c.CityName
);
GO

-- Include the current year for automatic inspections. 1900-01-01 was Monday.
DECLARE @StartDate DATE = '20220101';
DECLARE @EndDate DATE = DATEFROMPARTS(
    CASE WHEN YEAR(GETDATE()) > 2026 THEN YEAR(GETDATE()) ELSE 2026 END, 12, 31
);

WHILE @StartDate <= @EndDate
BEGIN
    DECLARE @DateID INT = CONVERT(INT, CONVERT(CHAR(8), @StartDate, 112));
    INSERT INTO dim.DimDate (DateID, FullDate, Year, Quarter, Month, MonthName, IsWeekend)
    SELECT @DateID, @StartDate, YEAR(@StartDate), DATEPART(QUARTER, @StartDate),
           MONTH(@StartDate), DATENAME(MONTH, @StartDate),
           CASE WHEN DATEDIFF(DAY, '19000101', @StartDate) % 7 IN (4, 5) THEN 1 ELSE 0 END
    WHERE NOT EXISTS (
        SELECT 1 FROM dim.DimDate WITH (UPDLOCK, HOLDLOCK) WHERE DateID = @DateID
    );
    SET @StartDate = DATEADD(DAY, 1, @StartDate);
END
GO

PRINT 'Schema and sample dimensions ready.';
GO
