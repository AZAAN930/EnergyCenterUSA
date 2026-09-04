using Backend.Contracts;
using Microsoft.Data.SqlClient;

namespace Backend.Data;

public sealed class LiveFeedRepository(SqlConnectionFactory factory)
{
    private const string Columns="id,display_id,name,type,phone,email,address,zipcode,status,opened_at,created_at,email_subject,email_body,updated_at";
    public async Task<LiveFeedResponse?> GetByIdAsync(long id,CancellationToken token){await using var c=factory.CreateConnection();await c.OpenAsync(token);await using var cmd=new SqlCommand($"SELECT {Columns} FROM lead_management.live_feed WHERE id=@id",c);cmd.Parameters.AddWithValue("@id",id);await using var r=await cmd.ExecuteReaderAsync(token);return await r.ReadAsync(token)?Read(r):null;}
    public async Task<(IReadOnlyList<LiveFeedResponse> Items,long TotalCount)> GetPageAsync(int page,int pageSize,string? status,string? type,string field,string? search,DateOnly? openedFrom,DateOnly? openedTo,DateOnly? createdFrom,DateOnly? createdTo,CancellationToken token)
    {
        const string sql="""
        SELECT id,display_id,name,type,phone,email,address,zipcode,status,opened_at,created_at,email_subject,email_body,updated_at,COUNT_BIG(*) OVER()
        FROM lead_management.live_feed WHERE (@status IS NULL OR status=@status) AND (@type IS NULL OR type=@type)
        AND (@search IS NULL OR (@field='id' AND (display_id LIKE @search OR CONVERT(varchar(30),id) LIKE @search)) OR (@field='name' AND name LIKE @search) OR (@field='zipcode' AND zipcode LIKE @search))
        AND (@of IS NULL OR opened_at>=@of) AND (@ot IS NULL OR opened_at<DATEADD(day,1,@ot)) AND (@cf IS NULL OR created_at>=@cf) AND (@ct IS NULL OR created_at<DATEADD(day,1,@ct))
        ORDER BY CASE WHEN opened_at IS NULL THEN 1 ELSE 0 END,opened_at DESC,id DESC OFFSET ((@page-1)*@size) ROWS FETCH NEXT @size ROWS ONLY;
        """;
        await using var c=factory.CreateConnection();await c.OpenAsync(token);await using var cmd=new SqlCommand(sql,c);Add(cmd,"@page",page);Add(cmd,"@size",pageSize);Add(cmd,"@status",status);Add(cmd,"@type",type);Add(cmd,"@field",field);Add(cmd,"@search",string.IsNullOrWhiteSpace(search)?null:$"%{search}%");Add(cmd,"@of",openedFrom?.ToDateTime(TimeOnly.MinValue));Add(cmd,"@ot",openedTo?.ToDateTime(TimeOnly.MinValue));Add(cmd,"@cf",createdFrom?.ToDateTime(TimeOnly.MinValue));Add(cmd,"@ct",createdTo?.ToDateTime(TimeOnly.MinValue));var items=new List<LiveFeedResponse>();long total=0;await using var r=await cmd.ExecuteReaderAsync(token);while(await r.ReadAsync(token)){total=r.GetInt64(14);items.Add(Read(r));}return(items,total);
    }
    public async Task<LiveFeedResponse?> RecordEmailOpenedAsync(long id,string actor,CancellationToken token)
    {
        const string sql="""
        EXEC sys.sp_set_session_context @key=N'app.actor',@value=@actor;
        UPDATE lf SET name=p.name,type=p.type,phone=p.phone,email=p.email,address=p.address,zipcode=p.zipcode,status='Email Opened',opened_at=SYSUTCDATETIME(),created_at=p.created_at,email_subject=p.email_subject,email_body=p.email_body,updated_at=SYSUTCDATETIME()
        FROM lead_management.live_feed lf JOIN lead_management.prospects p ON p.id=lf.id WHERE lf.id=@id;
        IF @@ROWCOUNT=0 INSERT INTO lead_management.live_feed(id,name,type,phone,email,address,zipcode,status,opened_at,created_at,email_subject,email_body,updated_at)
        SELECT id,name,type,phone,email,address,zipcode,'Email Opened',SYSUTCDATETIME(),created_at,email_subject,email_body,SYSUTCDATETIME() FROM lead_management.prospects WHERE id=@id;
        SELECT id,display_id,name,type,phone,email,address,zipcode,status,opened_at,created_at,email_subject,email_body,updated_at FROM lead_management.live_feed WHERE id=@id;
        """;
        await using var c=factory.CreateConnection();await c.OpenAsync(token);await using var cmd=new SqlCommand(sql,c);Add(cmd,"@id",id);Add(cmd,"@actor",actor);await using var r=await cmd.ExecuteReaderAsync(token);return await r.ReadAsync(token)?Read(r):null;
    }
    private static void Add(SqlCommand c,string n,object? v)=>c.Parameters.AddWithValue(n,v??DBNull.Value);
    private static LiveFeedResponse Read(SqlDataReader r)=>new(r.GetInt64(0),r.GetString(1),r.GetString(2),r.GetString(3),r.IsDBNull(4)?null:r.GetString(4),r.IsDBNull(5)?null:r.GetString(5),r.IsDBNull(6)?null:r.GetString(6),r.IsDBNull(7)?null:r.GetString(7),r.GetString(8),r.GetFieldValue<DateTimeOffset>(9),r.GetFieldValue<DateTimeOffset>(10),r.IsDBNull(11)?null:r.GetString(11),r.IsDBNull(12)?null:r.GetString(12),r.GetFieldValue<DateTimeOffset>(13));
}
